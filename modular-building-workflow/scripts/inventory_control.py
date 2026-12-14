"""Read-only inventory of an assets/instances architectural control file."""
import argparse
import collections
import hashlib
import json
from pathlib import Path
import sys


def inventory(data, source=None, digest=None):
    raw = data.get('assets')
    if isinstance(raw, dict):
        assets = raw
        for key, asset in assets.items():
            if not isinstance(asset, dict) or asset.get('id', key) != key:
                raise ValueError('asset key/id mismatch: ' + str(key))
    elif isinstance(raw, list):
        assets = {}
        for asset in raw:
            aid = asset.get('id')
            if not isinstance(aid, str) or not aid or aid in assets:
                raise ValueError('missing or duplicate asset id')
            assets[aid] = asset
    else:
        raise ValueError('assets must be a dictionary or list')
    instances = data.get('instances')
    if not isinstance(instances, list):
        raise ValueError('instances must be a list')
    ids, refs, kinds, owners = set(), collections.Counter(), {}, collections.Counter()
    for item in instances:
        iid, aid = item.get('id'), item.get('asset_id')
        if not isinstance(iid, str) or not iid or iid in ids:
            raise ValueError('missing or duplicate instance id: ' + str(iid))
        if aid not in assets:
            raise ValueError('unknown asset reference: ' + str(aid))
        ids.add(iid)
        refs[aid] += 1
        kind = item.get('kind', 'unclassified')
        owners[item.get('owner', 'unclassified')] += 1
        group = kinds.setdefault(kind, {'instances': 0, 'assets': set()})
        group['instances'] += 1
        group['assets'].add(aid)
    return {
        'scope': 'source-control inventory only; not refined/approved asset count',
        'source': source, 'source_sha256': digest,
        'counts': {'zones': len(data.get('zones', [])), 'assets': len(assets),
                   'instances': len(instances), 'referenced_assets': len(refs),
                   'unused_assets': len(assets) - len(refs),
                   'assets_used_more_than_once': sum(n > 1 for n in refs.values())},
        'kinds': {k: {'instances': v['instances'], 'unique_assets': len(v['assets'])}
                  for k, v in sorted(kinds.items())},
        'owners': dict(sorted(owners.items())),
        'reuse_candidates': [
            {'asset_id': aid, 'name': assets[aid].get('name'),
             'module_code': assets[aid].get('module_code'), 'instances': count,
             'size_xyz': assets[aid].get('size_xyz'),
             'socket_status': 'unverified; existing points may only describe envelope'}
            for aid, count in refs.most_common() if count > 1],
        'geometry_verified': False, 'visual_approved': False,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('control', type=Path)
    p.add_argument('--out', type=Path)
    p.add_argument('--force', action='store_true', help='replace existing report, never source')
    a = p.parse_args()
    source = a.control.resolve()
    before = source.read_bytes()
    result = inventory(json.loads(before.decode('utf-8-sig')), source.name, hashlib.sha256(before).hexdigest())
    payload = json.dumps(result, ensure_ascii=False, indent=2)
    if a.out:
        dest = a.out.resolve()
        if dest == source or (dest.exists() and dest.samefile(source)):
            raise ValueError('output must not overwrite source')
        if dest.exists() and not a.force:
            raise FileExistsError('report exists; choose a new path or --force')
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(payload, encoding='utf-8')
        print(json.dumps({'report': dest.name, **result['counts']}, ensure_ascii=False))
    else:
        print(payload)
    if source.read_bytes() != before:
        raise RuntimeError('source changed during inventory; do not accept this snapshot')


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as e:
        print('INVENTORY_ERROR: ' + str(e), file=sys.stderr)
        raise SystemExit(1)
