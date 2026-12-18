"""Persist collected originals and incrementally analyze their duties on CPU."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import tempfile

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / 'private' / 'semantic'
MODEL = 'sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'
REVISION = 'e8f8c211226b894fcb81acc59f3b34ba3efd5f42'
MAX_TOKENS = 128
THRESHOLD = 0.65


def duties(text: str) -> list[str]:
    starts = {'주요업무', '담당업무', '수행업무'}
    stops = {'자격요건', '지원자격', '필수요건', '우대사항', '우대요건', '근무조건', '혜택및복지', '채용절차'}
    lines, inside = [], False
    for line in text.splitlines():
        line = line.strip()
        heading = re.sub(r'[^\w]', '', line)
        if heading in starts:
            inside = True
            continue
        if inside and heading in stops:
            break
        if inside and line:
            lines.append(line)
    bullet = r'^[-•·▪▶✓✔]\s*'
    if any(re.match(bullet, line) for line in lines):
        result = []
        for line in lines:
            if re.match(bullet, line):
                result.append(re.sub(bullet, '', line))
            elif result and not re.match(r'^\d{1,2}\s', line) and not line.endswith(('다.', '요.')):
                # OCR often wraps one bullet across several physical lines.
                result[-1] += ' ' + line
    else:
        result = lines
    return list(dict.fromkeys(re.sub(r'\s+', ' ', line).strip() for line in result if len(line) >= 8))


def write_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, suffix='.tmp', delete=False) as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        temporary = Path(stream.name)
    temporary.replace(path)


def save_document(job: dict, store: Path = STORE) -> bool:
    raw = (job.get('직무내용') or '').strip()
    if not raw or raw == '정보 없음':
        return False  # A failed detail fetch must not replace an earlier original.
    job_id = str(job.get('rec_idx') or '')
    if not job_id:
        match = re.search(r'[?&]rec_idx=(\d+)', job.get('link', ''))
        job_id = match[1] if match else ''
    if not re.fullmatch(r'\d+', job_id):
        raise ValueError('A numeric Saramin rec_idx is required')
    document = {'job_id': job_id, 'company': job.get('company', ''), 'title': job.get('title', ''),
                'link': job.get('link', ''), 'raw_text': raw, 'source_kind': job.get('직무내용_출처', 'text'),
                'collected_at': job.get('crawled_at') or datetime.now(timezone.utc).isoformat()}
    write_json(store / 'documents' / f'{job_id}.json', document)
    return True


def sentence_key(text: str) -> str:
    return hashlib.sha256(f'{MODEL}\n{REVISION}\n{MAX_TOKENS}\n{text}'.encode()).hexdigest()


def load_model(store: Path):
    import torch
    from sentence_transformers import SentenceTransformer
    torch.set_num_threads(4)
    local = store / 'model'
    if (local / 'model.safetensors').exists():
        metadata = json.loads((local / 'revision.json').read_text(encoding='utf-8'))
        if metadata.get('model') != MODEL or metadata.get('revision') != REVISION:
            raise ValueError('Local model revision does not match the configured model')
        model = SentenceTransformer(str(local), device='cpu', local_files_only=True)
    else:
        model = SentenceTransformer(MODEL, revision=REVISION, device='cpu', cache_folder=str(store / 'model-cache'))
    if model.max_seq_length != MAX_TOKENS:
        raise ValueError('Unexpected model input length; embedding cache version must change')
    return model


def cluster_vectors(vectors, threshold: float):
    import numpy as np
    from sklearn.cluster import AgglomerativeClustering
    similarity = np.clip(vectors @ vectors.T, -1, 1)
    distance = np.maximum(1 - similarity, 0)
    np.fill_diagonal(distance, 0)
    # Complete linkage prevents an indirect A-B-C chain from becoming one topic.
    if len(vectors) < 2:
        return np.zeros(len(vectors), dtype=int), similarity
    labels = AgglomerativeClustering(n_clusters=None, metric='precomputed', linkage='complete',
                                    distance_threshold=1-threshold).fit_predict(distance)
    return labels, similarity


def analyze_documents(store: Path = STORE) -> dict:
    import numpy as np
    documents = [json.loads(p.read_text(encoding='utf-8')) for p in sorted((store / 'documents').glob('*.json'))]
    records, missing = [], []
    for document in documents:
        items = duties(document['raw_text'])
        if not items:
            missing.append(document['job_id'])
        records.extend({'job_id': document['job_id'], 'company': document['company'], 'text': text,
                        'source_kind': document['source_kind']} for text in items)
    content = [{k: v for k, v in document.items() if k != 'collected_at'} for document in documents]
    digest = hashlib.sha256(json.dumps([MODEL, REVISION, THRESHOLD, content], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    result_path = store / 'result.json'
    previous = json.loads(result_path.read_text(encoding='utf-8')) if result_path.exists() else {}
    texts = list(dict.fromkeys(r['text'] for r in records))
    cache_dir = store / 'embeddings'
    cache_dir.mkdir(parents=True, exist_ok=True)
    vectors, pending = {}, []
    too_long = [text for text in previous.get('stats', {}).get('too_long', []) if text in texts] if previous.get('revision') == REVISION else []
    for text in texts:
        if text in too_long:
            continue
        path = cache_dir / f'{sentence_key(text)}.npy'
        try:
            vector = np.load(path, allow_pickle=False)
            if vector.shape != (384,) or not np.isfinite(vector).all():
                raise ValueError('Invalid embedding')
            vectors[text] = vector
        except (OSError, ValueError):
            pending.append(text)
    if previous and not pending:
        if previous.get('input_digest') == digest:
            return {**previous['stats'], 'new_embeddings': 0, 'cached_embeddings': len(vectors), 'updated': False}
    cached_count = len(vectors)
    if pending:
        model = load_model(store)
        new_too_long = [text for text in pending if len(model.tokenizer.encode(text, truncation=False)) > MAX_TOKENS]
        too_long.extend(new_too_long)
        ready = [text for text in pending if text not in too_long]
        if ready:
            encoded = model.encode(ready, batch_size=2, normalize_embeddings=True, show_progress_bar=False)
            for text, vector in zip(ready, encoded):
                if vector.shape != (384,) or not np.isfinite(vector).all():
                    raise ValueError('Model returned an invalid embedding')
                path = cache_dir / f'{sentence_key(text)}.npy'
                with tempfile.NamedTemporaryFile(dir=cache_dir, suffix='.tmp', delete=False) as stream:
                    np.save(stream, vector, allow_pickle=False)
                    temporary = Path(stream.name)
                temporary.replace(path)
                vectors[text] = vector
    included = [r for r in records if r['text'] in vectors]
    groups = []
    if included:
        matrix = np.stack([vectors[r['text']] for r in included])
        labels, similarity = cluster_vectors(matrix, THRESHOLD)
        for label in sorted(set(labels)):
            ids = np.flatnonzero(labels == label).tolist()
            posting_count = len({included[i]['job_id'] for i in ids})
            if posting_count < 2:
                continue
            representative = ids[int(np.argmax(similarity[np.ix_(ids, ids)].mean(axis=1)))]
            groups.append({'representative': included[representative]['text'], 'posting_count': posting_count,
                           'sentences': [included[i] for i in ids]})
    groups.sort(key=lambda g: (-g['posting_count'], g['representative']))
    stats = {'document_count': len(documents), 'sentence_count': len(records), 'embedded_sentences': len(included),
             'new_embeddings': len(vectors)-cached_count, 'cached_embeddings': cached_count,
             'no_duties_ids': missing, 'too_long': too_long, 'group_count': len(groups)}
    result = {'input_digest': digest, 'model': MODEL, 'revision': REVISION, 'threshold': THRESHOLD,
              'generated_at': datetime.now(timezone.utc).isoformat(), 'stats': stats, 'groups': groups,
              'sentences': included}
    # Publish the result only after every embedding and clustering step succeeds.
    write_json(result_path, result)
    return {**stats, 'updated': True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    result = analyze_documents()
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
