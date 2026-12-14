"""Check declared kit metadata/socket transforms, never claim mesh or art QA."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys


class ContractError(ValueError):
    pass


def require(ok, text):
    if not ok:
        raise ContractError(text)


def number(x):
    try:
        return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
    except OverflowError:
        return False


def vector(v, path, n=3):
    require(isinstance(v, list) and len(v) == n and all(number(x) for x in v), path + ': finite vector required')
    return v


def dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def angle(a, b):
    # Rotation matrices rounded for JSON need not yield perfectly unit vectors.
    x, y, z = a
    u, v, w = b
    cross = math.hypot(y*w - z*v, z*u - x*w, x*v - y*u)
    return math.degrees(math.atan2(cross, dot(a, b)))


def within(error, limit):
    # The limit is inclusive; tolerate roundoff, not extra physical clearance.
    return error <= limit or math.isclose(error, limit, rel_tol=1e-12, abs_tol=min(1e-12, limit*1e-8))


def rotation(m, v):
    return [dot(row[:3], v) for row in m[:3]]


def point(m, v):
    return [dot(row[:3], v) + row[3] for row in m[:3]]


def matrix(m, path):
    require(isinstance(m, list) and len(m) == 4, path + ': 4x4 matrix required')
    for row in m:
        vector(row, path, 4)
    require(max(abs(a-b) for a, b in zip(m[3], [0, 0, 0, 1])) < 1e-6, path + ': invalid homogeneous row')
    r = [v[:3] for v in m[:3]]
    require(all(abs(dot(r[i], r[j]) - int(i == j)) < 1e-5 for i in range(3) for j in range(3)), path + ': scale/shear forbidden; use a dimension variant')
    det = (r[0][0]*(r[1][1]*r[2][2]-r[1][2]*r[2][1])
           - r[0][1]*(r[1][0]*r[2][2]-r[1][2]*r[2][0])
           + r[0][2]*(r[1][0]*r[2][1]-r[1][1]*r[2][0]))
    require(abs(det-1) < 1e-5, path + ': reflection forbidden; use a mirrored asset')
    return m


def index(rows, path):
    require(isinstance(rows, list), path + ': list required')
    out = {}
    for row in rows:
        require(isinstance(row, dict), path + ': object required')
        key = row.get('id')
        require(isinstance(key, str) and bool(key.strip()) and key not in out, path + ': missing/duplicate id ' + str(key))
        out[key] = row
    return out


def validate(data, stage='plan'):
    errors, warnings, connections = [], [], []
    report = {'scope': 'declared metadata and socket transforms only; actual meshes not read',
              'stage': stage, 'geometry_verified': False, 'visual_approval': False,
              'runtime_verified': False, 'errors': errors, 'warnings': warnings,
              'connections': connections}
    try:
        require(isinstance(data, dict) and type(data.get('schema_version')) is int and data['schema_version'] == 1, 'schema_version must be integer 1')
        project = data.get('project', {})
        require(project.get('units') == 'm' and project.get('up_axis') == 'Y', 'v1 contract requires explicit meters and Y-up; convert source basis first')
        require(isinstance(project.get('id'), str) and bool(project['id'].strip()), 'project.id required')
        t = data.get('tolerances', {})
        for k in ['position_m', 'angle_deg', 'profile_m']:
            require(number(t.get(k)) and t[k] > 0, 'positive tolerance required: ' + k)
        require(t['angle_deg'] < 90, 'angle tolerance must be less than 90 degrees')
        mats = index(data.get('materials', []), 'materials')
        mods = index(data.get('modules', []), 'modules')
        groups = index(data.get('assemblies', []), 'assemblies')
        for label, items in [('modules', mods), ('assemblies', groups)]:
            if not items:
                if stage == 'assemble':
                    raise ContractError('assemble requires nonempty ' + label)
                warnings.append(label + ' empty; planning is incomplete')
        sockets = {}
        for mid, mod in mods.items():
            require(isinstance(mod.get('family'), str) and bool(mod['family']), mid + ': family required')
            for key in ['dimensions_m', 'pivot_m']:
                if mod.get(key) is None and stage == 'plan':
                    warnings.append(mid + ': unresolved ' + key)
                else:
                    v = vector(mod.get(key), mid + '.' + key)
                    if key == 'dimensions_m':
                        require(all(x > 0 for x in v), mid + ': dimensions must be positive')
            require(isinstance(mod.get('materials', []), list), mid + ': materials must be a list')
            for mat in mod.get('materials', []):
                require(isinstance(mat, str) and mat in mats, mid + ': unknown material ' + str(mat))
            sockets[mid] = index(mod.get('sockets', []), mid + '.sockets')
            for sid, s in sockets[mid].items():
                tag = mid + '.' + sid
                require(isinstance(s.get('interface'), str) and bool(s['interface']), tag + ': interface required')
                vector(s.get('position_m'), tag + '.position_m')
                n = vector(s.get('normal'), tag + '.normal')
                v = vector(s.get('tangent'), tag + '.tangent')
                require(abs(dot(n, n)-1) < 1e-5 and abs(dot(v, v)-1) < 1e-5 and abs(dot(n, v)) < 1e-5, tag + ': normal/tangent must be unit and perpendicular')
                profile = s.get('profile_m')
                require(isinstance(profile, list) and len(profile) > 0 and all(number(x) and x > 0 for x in profile), tag + ': positive profile dimensions required')
        for gid, group in groups.items():
            instances = index(group.get('instances', []), gid + '.instances')
            joins = group.get('connections', [])
            require(isinstance(joins, list), gid + ': connections must be a list')
            if stage == 'assemble':
                require(len(instances) >= 2 and len(joins) >= 1, gid + ': assembly test needs at least 2 instances and 1 connection')
            for iid, inst in instances.items():
                require(inst.get('module') in mods, gid + ': unknown module at ' + iid)
                matrix(inst.get('matrix'), gid + '.' + iid)
            used = set()
            for ci, join in enumerate(joins):
                tag = gid + '.connection[' + str(ci) + ']'
                try:
                    ends = []
                    for name in ['a', 'b']:
                        e = join.get(name, {})
                        iid, sid = e.get('instance'), e.get('socket')
                        require(iid in instances, tag + ': unknown instance ' + str(iid))
                        inst = instances[iid]
                        require(sid in sockets[inst['module']], tag + ': unknown socket ' + str(sid))
                        key = (iid, sid)
                        require(key not in used, tag + ': socket already connected ' + str(key))
                        s = sockets[inst['module']][sid]
                        ends.append((key, inst, s))
                    require(ends[0][0] != ends[1][0], tag + ': socket cannot connect to itself')
                    (_, ia, a), (_, ib, b) = ends
                    require(a['interface'] == b['interface'], tag + ': interface mismatch')
                    require(len(a['profile_m']) == len(b['profile_m']) and
                            all(within(abs(x-y), t['profile_m']) for x, y in zip(a['profile_m'], b['profile_m'])),
                            tag + ': profile mismatch')
                    gap = math.dist(point(ia['matrix'], a['position_m']), point(ib['matrix'], b['position_m']))
                    normal_error = angle(rotation(ia['matrix'], a['normal']), [-v for v in rotation(ib['matrix'], b['normal'])])
                    twist = angle(rotation(ia['matrix'], a['tangent']), rotation(ib['matrix'], b['tangent']))
                    connections.append({'assembly': gid, 'index': ci, 'gap_m': gap, 'normal_error_deg': normal_error, 'twist_error_deg': twist})
                    require(within(gap, t['position_m']), tag + ': socket gap exceeds tolerance')
                    require(within(max(normal_error, twist), t['angle_deg']), tag + ': orientation/twist mismatch')
                    used.update([ends[0][0], ends[1][0]])
                except (ValueError, TypeError, KeyError, AttributeError) as e:
                    errors.append(str(e))
    except (ValueError, TypeError, KeyError, AttributeError) as e:
        errors.append(str(e))
    report['contract_ok'] = not errors
    report['status'] = ('failed' if errors else 'plan_incomplete' if stage == 'plan' and warnings
                        else 'plan_contract_passed' if stage == 'plan' else 'assembly_contract_passed')
    return report


def file_references(data, base):
    refs = []
    c = data.get('control', {})
    if c.get('source'):
        refs.append((c['source'], c.get('source_sha256')))
    for mod in data.get('modules', []):
        for name in mod.get('files', {}).values():
            if name:
                refs.append((name, None))
    return [((base / name).resolve(), expected) for name, expected in refs]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('kit', type=Path)
    p.add_argument('--stage', choices=['plan', 'assemble'], default='plan')
    p.add_argument('--check-files', action='store_true', help='check declared paths/source hash, not mesh contents')
    p.add_argument('--out', type=Path)
    p.add_argument('--force', action='store_true')
    a = p.parse_args()
    path = a.kit.resolve()
    raw = path.read_bytes()
    data = json.loads(raw.decode('utf-8-sig'))
    result = validate(data, a.stage)
    refs = file_references(data, path.parent)
    try:
        if a.check_files:
            for ref, expected in refs:
                require(ref.is_file(), 'missing declared file: ' + ref.name)
                if expected:
                    require(hashlib.sha256(ref.read_bytes()).hexdigest() == expected, 'source hash mismatch: ' + ref.name)
            if a.stage == 'assemble':
                require(all(m.get('files', {}).get('mesh') for m in data.get('modules', [])), 'file check requires mesh path for each module')
            result['declared_files_checked'] = len(refs)
    except (ValueError, TypeError, AttributeError, OSError) as e:
        result['errors'].append(str(e))
        result['status'], result['contract_ok'] = 'failed', False
    result['input_sha256'] = hashlib.sha256(raw).hexdigest()
    result['source'] = path.name
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if a.out:
        dest = a.out.resolve()
        protected = [path, *(p for p, _ in refs)]
        require(dest not in protected and not (dest.exists() and any(
            p.exists() and dest.samefile(p) for p in protected
        )), 'output must not overwrite input or referenced assets')
        require(not dest.exists() or a.force, 'report exists; choose a new path or --force')
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding='utf-8')
    print(text)
    require(path.read_bytes() == raw, 'kit changed during validation; discard result')
    return 0 if result['contract_ok'] else 1


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    try:
        raise SystemExit(main())
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as e:
        print('KIT_ERROR: ' + str(e), file=sys.stderr)
        raise SystemExit(1)
