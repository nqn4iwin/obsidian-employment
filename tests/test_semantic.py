import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import numpy as np
from employment_tools.semantic import duties, cluster_vectors, save_document, analyze_documents, sentence_key

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'crawler'))
from core import BaseCrawler
from saramin_crawler import SaraminCrawler, main as crawler_main


def job(identifier='7', text='모델 API 개발'):
    return {'rec_idx':identifier, 'company':'테스트 회사', 'title':'엔지니어',
            'link':f'https://www.saramin.co.kr/zf_user/jobs/view?rec_idx={identifier}',
            '직무내용':f'주요 업무\n- {text}\n자격 요건\n- Python 개발 경험', 'deadline':'상시'}


def fake_model():
    def encode(texts, **kwargs):
        vectors = np.zeros((len(texts),384), dtype=np.float32)
        for i,text in enumerate(texts):
            vectors[i,sum(map(ord,text)) % 384] = 1
        return vectors
    model = Mock()
    model.tokenizer.encode.side_effect = lambda text, **kwargs: [1]*129 if text.startswith('한도 초과') else [1]*10
    model.encode.side_effect = encode
    return model


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        temporary_root = Path(__file__).resolve().parents[1] / 'private'
        temporary_root.mkdir(exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(dir=temporary_root)
        self.addCleanup(self.directory.cleanup)
        self.store = Path(self.directory.name) / 'semantic'

    def test_section_boundaries_and_deduplication(self):
        text = '팀 소개\nPython 개발 회사\n[주요 업무]\n- 모델 API 개발\n- 모델 API 개발\n- 데이터 처리 자동화\n[자격 요건]\n- Python 경험 필요'
        self.assertEqual(duties(text), ['모델 API 개발', '데이터 처리 자동화'])

    def test_missing_duties_is_not_an_entire_document(self):
        self.assertEqual(duties('회사 소개\nPython 프로젝트 개발\n자격요건\n실무 경험 필요'), [])

    def test_ocr_wrapped_bullets_and_explanatory_prose(self):
        text = '주요업무\n소개 문장입니다.\n01 현장 구축\n· 병원 인터페이스(EMR/LIS\n연계 등) 설계 및 연동\n· Docker 기반 배포\n단순 설치 업무가 아닙니다.\n자격요건\nLinux 경험'
        self.assertEqual(duties(text), ['병원 인터페이스(EMR/LIS 연계 등) 설계 및 연동', 'Docker 기반 배포'])

    def test_complete_linkage_rejects_a_similarity_chain(self):
        angles = np.deg2rad([0,30,60])
        labels,similarity = cluster_vectors(np.column_stack([np.cos(angles),np.sin(angles)]),0.8)
        self.assertGreater(similarity[0,1],0.8)
        self.assertGreater(similarity[1,2],0.8)
        self.assertLess(similarity[0,2],0.8)
        self.assertNotEqual(labels[0],labels[2])

    def test_shared_sentence_embedded_once_and_postings_counted_separately(self):
        save_document(job('7'),self.store)
        save_document(job('8'),self.store)
        model = fake_model()
        with patch('employment_tools.semantic.load_model',return_value=model):
            stats=analyze_documents(self.store)
        self.assertEqual(stats['new_embeddings'],1)
        self.assertEqual(stats['embedded_sentences'],2)
        result=json.loads((self.store/'result.json').read_text(encoding='utf-8'))
        self.assertEqual(result['groups'][0]['posting_count'],2)
        self.assertEqual(model.encode.call_args.args[0],['모델 API 개발'])

    def test_recollection_reuses_cache_without_loading_model(self):
        save_document(job(),self.store)
        with patch('employment_tools.semantic.load_model',return_value=fake_model()):analyze_documents(self.store)
        save_document(job(),self.store)
        with patch('employment_tools.semantic.load_model') as load:
            stats=analyze_documents(self.store)
        load.assert_not_called()
        self.assertFalse(stats['updated'])
        self.assertEqual(stats['new_embeddings'],0)

    def test_changed_document_only_embeds_new_sentence(self):
        save_document(job('7'),self.store);save_document(job('8'),self.store)
        with patch('employment_tools.semantic.load_model',return_value=fake_model()):analyze_documents(self.store)
        save_document(job('7','고객 요구사항 분석'),self.store)
        model=fake_model()
        with patch('employment_tools.semantic.load_model',return_value=model):stats=analyze_documents(self.store)
        self.assertEqual(model.encode.call_args.args[0],['고객 요구사항 분석'])
        self.assertEqual(stats['cached_embeddings'],1)
        self.assertEqual(stats['new_embeddings'],1)

    def test_failed_model_keeps_original_and_previous_result_for_retry(self):
        save_document(job(),self.store)
        with patch('employment_tools.semantic.load_model',return_value=fake_model()):analyze_documents(self.store)
        previous=(self.store/'result.json').read_bytes()
        save_document(job('7','고객 요구사항 분석'),self.store)
        with patch('employment_tools.semantic.load_model',side_effect=RuntimeError('offline')):
            with self.assertRaises(RuntimeError):analyze_documents(self.store)
        self.assertEqual((self.store/'result.json').read_bytes(),previous)
        self.assertIn('고객 요구사항',json.loads((self.store/'documents/7.json').read_text(encoding='utf-8'))['raw_text'])

    def test_missing_detail_does_not_erase_original_and_ids_are_safe(self):
        save_document(job(),self.store)
        previous=(self.store/'documents/7.json').read_bytes()
        self.assertFalse(save_document({**job(),'직무내용':'정보 없음'},self.store))
        self.assertEqual((self.store/'documents/7.json').read_bytes(),previous)
        with self.assertRaises(ValueError):save_document(job('../escape'),self.store)

    def test_no_duties_or_too_long_is_not_silently_embedded(self):
        save_document({**job(),'직무내용':'회사 소개만 있습니다.'},self.store)
        with patch('employment_tools.semantic.load_model') as load:stats=analyze_documents(self.store)
        load.assert_not_called()
        self.assertEqual(stats['no_duties_ids'],['7'])
        save_document(job('8','한도 초과 문장 테스트'),self.store)
        model=fake_model()
        with patch('employment_tools.semantic.load_model',return_value=model):stats=analyze_documents(self.store)
        model.encode.assert_not_called()
        self.assertEqual(len(stats['too_long']),1)
        with patch('employment_tools.semantic.load_model') as load:analyze_documents(self.store)
        load.assert_not_called()

    def test_corrupt_embedding_is_recomputed(self):
        save_document(job(),self.store)
        with patch('employment_tools.semantic.load_model',return_value=fake_model()):analyze_documents(self.store)
        (self.store/'embeddings'/f'{sentence_key("모델 API 개발")}.npy').write_bytes(b'broken')
        with patch('employment_tools.semantic.load_model',return_value=fake_model()):stats=analyze_documents(self.store)
        self.assertEqual(stats['new_embeddings'],1)

    def test_batch_collection_runs_analysis_once_and_preserves_duplicate_raw(self):
        crawler=SaraminCrawler()
        output=Path(self.directory.name)/'content/수집 공고'
        documents=[job('7'),job('8')]
        with patch.object(crawler,'search_jobs',return_value=documents), patch('core.save_document',side_effect=lambda j:save_document(j,self.store)), patch('core.analyze_documents',side_effect=lambda:analyze_documents(self.store)) as analyze, patch('employment_tools.semantic.load_model',return_value=fake_model()):
            crawler.run_advanced_crawler([{'keyword':'FDE'}],str(output))
            analyze.assert_called_once()
            self.assertEqual(len(list(output.glob('*.md'))),1) # Same display filename, distinct IDs still preserved.
            self.assertEqual(len(list((self.store/'documents').glob('*.json'))),2)

    def test_analysis_failure_does_not_lose_saved_markdown(self):
        crawler=BaseCrawler()
        output=Path(self.directory.name)/'content/수집 공고'
        with patch('core.save_document',side_effect=lambda j:save_document(j,self.store)), patch('core.analyze_documents',side_effect=RuntimeError('offline')):
            path=crawler.save_to_md(job(),str(output))
            crawler.finish_collection()
        self.assertTrue(Path(path).exists())
        self.assertTrue((self.store/'documents/7.json').exists())

    def test_direct_url_collection_also_finishes_analysis(self):
        with patch('saramin_crawler.SaraminCrawler') as crawler_class, patch('sys.argv',['crawl','--link','https://www.saramin.co.kr/?rec_idx=7']):
            crawler=crawler_class.return_value
            crawler.load_config.return_value={}
            crawler.fetch_job_by_url.return_value=job()
            crawler.save_to_md.return_value='job.md'
            with self.assertRaises(SystemExit) as stopped:crawler_main()
        self.assertEqual(stopped.exception.code,0)
        crawler.finish_collection.assert_called_once()


if __name__=='__main__':unittest.main()
