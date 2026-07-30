from __future__ import annotations
import argparse, hashlib, json, tempfile, zipfile
from pathlib import Path


def sha256_file(path: Path) -> str:
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1<<20),b''): h.update(chunk)
    return h.hexdigest()


def validate(folder: Path) -> list[str]:
    errors=[]
    manifest_path=folder/'artifact_manifest.json'; success_path=folder/'SUCCESS.marker'
    if not manifest_path.exists(): return ['artifact_manifest.json ausente.']
    if not success_path.exists(): return ['SUCCESS.marker ausente.']
    manifest=json.loads(manifest_path.read_text(encoding='utf-8'))
    success=json.loads(success_path.read_text(encoding='utf-8'))
    run_id=manifest.get('run_id')
    if success.get('run_id')!=run_id: errors.append('run_id divergente no SUCCESS.marker.')
    for name,meta in manifest.get('files',{}).items():
        path=folder/name
        if not path.exists(): errors.append(f'Arquivo ausente: {name}'); continue
        if sha256_file(path)!=meta.get('sha256'): errors.append(f'Hash divergente: {name}')
        if path.stat().st_size!=int(meta.get('size_bytes',-1)): errors.append(f'Tamanho divergente: {name}')
    if success.get('artifact_manifest_sha256')!=sha256_file(manifest_path): errors.append('Hash do artifact_manifest divergente no SUCCESS.marker.')
    summary=folder/'simulation_summary.json'
    if summary.exists() and success.get('summary_sha256')!=sha256_file(summary): errors.append('Hash do summary divergente no SUCCESS.marker.')
    return errors


def main():
    ap=argparse.ArgumentParser(description='Valida um diretório run_* ou ZIP de resultados do L3 RAN Simulator.')
    ap.add_argument('path'); args=ap.parse_args(); src=Path(args.path)
    if src.suffix.lower()=='.zip':
        with tempfile.TemporaryDirectory() as td:
            with zipfile.ZipFile(src) as z: z.extractall(td)
            roots=[p for p in Path(td).iterdir() if p.is_dir()]
            folder=roots[0] if len(roots)==1 else Path(td)
            errors=validate(folder)
    else: errors=validate(src)
    if errors:
        print('FAILED_ARTIFACT_SET_INTEGRITY')
        for e in errors: print('-',e)
        raise SystemExit(2)
    print('PASSED_ARTIFACT_SET_INTEGRITY')

if __name__=='__main__': main()
