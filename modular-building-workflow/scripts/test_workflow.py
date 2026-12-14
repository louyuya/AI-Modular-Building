"""Synthetic regression tests; no GPU, real asset production or engine writes."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
from inventory_control import inventory
from validate_kit import validate

HERE = Path(__file__).resolve().parent


def fixture():
    left = {'id': 'left', 'interface': 'wall:v1', 'position_m': [0, 0, 0],
            'normal': [-1, 0, 0], 'tangent': [0, 1, 0], 'profile_m': [3, .3]}
    right = copy.deepcopy(left)
    right.update(id='right', position_m=[2, 0, 0], normal=[1, 0, 0])
    def inst(i, x):
        return {'id': i, 'module': 'W', 'matrix': [[1,0,0,x],[0,1,0,0],[0,0,1,0],[0,0,0,1]]}
    return {'schema_version': 1, 'project': {'id': 'test', 'units': 'm', 'up_axis': 'Y'},
            'control': {'source': None},
            'tolerances': {'position_m': .001, 'angle_deg': .5, 'profile_m': .001},
            'materials': [{'id': 'stone'}],
            'modules': [{'id': 'W', 'family': 'wall', 'dimensions_m': [2,3,.3],
                         'pivot_m': [1,0,0], 'materials': ['stone'], 'sockets': [left, right]}],
            'assemblies': [{'id': 'test-bay', 'instances': [inst('A', 0), inst('B', 2)],
                            'connections': [{'a': {'instance': 'A', 'socket': 'right'},
                                             'b': {'instance': 'B', 'socket': 'left'}}]}]}


class Contracts(unittest.TestCase):
    def setUp(self):
        self.k = fixture()

    def fail_contract(self, text):
        result = validate(self.k, 'assemble')
        self.assertFalse(result['contract_ok'])
        self.assertIn(text, ' '.join(result['errors']))

    def test_straight_joint_and_pivot_not_double_applied(self):
        r = validate(self.k, 'assemble')
        self.assertEqual(r['status'], 'assembly_contract_passed')
        self.assertEqual(r['connections'][0]['gap_m'], 0)
        self.assertFalse(r['geometry_verified'])
        self.assertFalse(r['visual_approval'])

    def test_rotated_assembly_world_space(self):
        for i, x in zip(self.k['assemblies'][0]['instances'], (0, -2)):
            i['matrix'] = [[0,0,1,0],[0,1,0,0],[-1,0,0,x],[0,0,0,1]]
        self.assertTrue(validate(self.k, 'assemble')['contract_ok'])

    def test_gap(self):
        self.k['assemblies'][0]['instances'][1]['matrix'][0][3] += .01
        self.fail_contract('gap exceeds')

    def test_normal_wrong_direction(self):
        self.k['modules'][0]['sockets'][0]['normal'] = [1,0,0]
        self.fail_contract('orientation/twist')

    def test_upside_down_tangent(self):
        self.k['modules'][0]['sockets'][0]['tangent'] = [0,-1,0]
        self.fail_contract('orientation/twist')

    def test_profile(self):
        self.k['modules'][0]['sockets'][0]['profile_m'][1] = .31
        self.fail_contract('profile mismatch')

    def test_inclusive_profile_limit(self):
        profile = self.k['modules'][0]['sockets'][0]['profile_m']
        profile[1] = .301
        self.assertTrue(validate(self.k, 'assemble')['contract_ok'])
        profile[1] = .3010001
        self.fail_contract('profile mismatch')

    def test_inclusive_position_limit(self):
        a, b = self.k['assemblies'][0]['instances']
        for offset in (0, 100):
            a['matrix'][0][3] = offset
            b['matrix'][0][3] = offset + 2.001
            self.assertTrue(validate(self.k, 'assemble')['contract_ok'])
            b['matrix'][0][3] = offset + 2.0010001
            self.fail_contract('gap exceeds')

    def test_rounded_twist_near_limit(self):
        m = self.k['assemblies'][0]['instances'][1]['matrix']
        m[1:3] = [[0, .999964, -.009, 0], [0, .009, .999964, 0]]
        self.fail_contract('orientation/twist')
        self.assertAlmostEqual(validate(self.k, 'assemble')['connections'][0]['twist_error_deg'], .51567, places=5)
        m[1:3] = [[0, .99996, -.0085, 0], [0, .0085, .99996, 0]]
        self.assertTrue(validate(self.k, 'assemble')['contract_ok'])

    def test_interface(self):
        self.k['modules'][0]['sockets'][0]['interface'] = 'roof:v1'
        self.fail_contract('interface mismatch')

    def test_unknown_material(self):
        self.k['modules'][0]['materials'] = ['missing']
        self.fail_contract('unknown material')

    def test_unknown_module(self):
        self.k['assemblies'][0]['instances'][0]['module'] = 'missing'
        self.fail_contract('unknown module')

    def test_duplicate_instance(self):
        self.k['assemblies'][0]['instances'][1]['id'] = 'A'
        self.fail_contract('duplicate id')

    def test_nonuniform_scale(self):
        self.k['assemblies'][0]['instances'][0]['matrix'][0][0] = 2
        self.fail_contract('scale/shear')

    def test_shear(self):
        self.k['assemblies'][0]['instances'][0]['matrix'][0][1] = .1
        self.fail_contract('scale/shear')

    def test_mirror(self):
        self.k['assemblies'][0]['instances'][0]['matrix'][0][0] = -1
        self.fail_contract('reflection forbidden')

    def test_nonfinite(self):
        self.k['modules'][0]['sockets'][0]['position_m'][0] = float('nan')
        self.fail_contract('finite vector')

    def test_boolean_is_not_dimension(self):
        self.k['modules'][0]['dimensions_m'][0] = True
        self.fail_contract('finite vector')

    def test_basis_not_orthogonal(self):
        self.k['modules'][0]['sockets'][0]['tangent'] = [-1,0,0]
        self.fail_contract('unit and perpendicular')

    def test_reused_socket(self):
        g = self.k['assemblies'][0]
        g['connections'].append(copy.deepcopy(g['connections'][0]))
        self.fail_contract('already connected')

    def test_empty_template_not_production(self):
        k = json.loads((HERE.parent/'assets/kit.template.json').read_text(encoding='utf-8'))
        self.assertEqual(validate(k, 'plan')['status'], 'plan_incomplete')
        self.assertFalse(validate(k, 'assemble')['contract_ok'])

    def test_unresolved_dimension_plan_only(self):
        self.k['modules'][0]['dimensions_m'] = None
        self.assertEqual(validate(self.k, 'plan')['status'], 'plan_incomplete')
        self.fail_contract('finite vector')


class Inventory(unittest.TestCase):
    def test_reuse_not_refinement(self):
        d = {'assets': {'a': {'id':'a'}, 'b':{'id':'b'}},
             'instances': [{'id':'x','asset_id':'a','kind':'wall'},
                           {'id':'y','asset_id':'a','kind':'wall'}]}
        r = inventory(d)
        self.assertEqual(r['counts']['assets_used_more_than_once'], 1)
        self.assertEqual(r['counts']['unused_assets'], 1)
        self.assertFalse(r['geometry_verified'])

    def test_missing_reference(self):
        with self.assertRaises(ValueError):
            inventory({'assets': {}, 'instances': [{'id':'x','asset_id':'missing'}]})

    def test_duplicate_asset(self):
        with self.assertRaises(ValueError):
            inventory({'assets': [{'id':'x'}, {'id':'x'}], 'instances': []})


class CommandLine(unittest.TestCase):
    def run_tool(self, script, *args):
        return subprocess.run([sys.executable, '-B', str(HERE/script), *map(str,args)],
                              capture_output=True, encoding='utf-8')

    def test_wall_example_and_gap(self):
        examples = HERE.parent / 'examples'
        p = examples / 'wall-kit.json'
        run = self.run_tool('validate_kit.py', p, '--stage', 'assemble')
        self.assertEqual(run.returncode, 0, run.stderr)
        result = json.loads(run.stdout)
        self.assertEqual(result['status'], 'assembly_contract_passed')
        self.assertEqual(result['connections'][0]['gap_m'], 0)
        self.assertEqual(result['source'], p.name)
        k = json.loads(p.read_text(encoding='utf-8'))
        k['assemblies'][0]['instances'][1]['matrix'][0][3] = 2.01
        bad = validate(k, 'assemble')
        self.assertEqual(bad['status'], 'failed')
        self.assertAlmostEqual(bad['connections'][0]['gap_m'], 0.01)
        self.assertIn('socket gap exceeds tolerance', bad['errors'][0])
        source = examples / k['control']['source']
        run = self.run_tool('inventory_control.py', source)
        self.assertEqual(run.returncode, 0, run.stderr)
        summary = json.loads(run.stdout)
        self.assertEqual(summary['source'], source.name)
        self.assertEqual(summary['counts']['assets_used_more_than_once'], 1)
        self.assertEqual(summary['reuse_candidates'][0]['asset_id'], k['modules'][0]['id'])

    def test_force_does_not_overwrite_hardlink_to_input(self):
        import os
        with tempfile.TemporaryDirectory() as td:
            for script, data in [('validate_kit.py', fixture()),
                                 ('inventory_control.py', {'assets': [], 'instances': []})]:
                with self.subTest(script=script):
                    p = Path(td) / (script + '.json')
                    out = p.with_suffix('.hardlink')
                    before = json.dumps(data).encode()
                    p.write_bytes(before)
                    try:
                        os.link(p, out)
                    except OSError:
                        self.skipTest('filesystem does not support hard links')
                    run = self.run_tool(script, p, '--out', out, '--force')
                    self.assertEqual(run.returncode, 1)
                    self.assertEqual(p.read_bytes(), before)

    def test_json_report_and_immutable_input(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)/'kit.json'
            r = Path(td)/'report.json'
            p.write_text(json.dumps(fixture()), encoding='utf-8')
            before = p.read_bytes()
            run = self.run_tool('validate_kit.py', p, '--stage', 'assemble', '--out', r)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(p.read_bytes(), before)
            self.assertEqual(json.loads(r.read_text(encoding='utf-8'))['status'], 'assembly_contract_passed')
            self.assertEqual(self.run_tool('validate_kit.py', p, '--out', r).returncode, 1)
            self.assertEqual(self.run_tool('validate_kit.py', p, '--out', p, '--force').returncode, 1)
            self.assertEqual(p.read_bytes(), before)

    def test_missing_files_and_referenced_output_guard(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            source = td/'source.txt'
            source.write_text('protected', encoding='utf-8')
            k = fixture()
            k['control'] = {'source': 'source.txt', 'source_sha256': 'wrong'}
            p = td/'kit.json'
            p.write_text(json.dumps(k), encoding='utf-8')
            run = self.run_tool('validate_kit.py', p, '--check-files', '--out', source, '--force')
            self.assertEqual(run.returncode, 1)
            self.assertEqual(source.read_text(encoding='utf-8'), 'protected')
            k['control'] = {'source': 'missing.json'}
            p.write_text(json.dumps(k), encoding='utf-8')
            run = self.run_tool('validate_kit.py', p, '--check-files')
            self.assertEqual(run.returncode, 1)
            self.assertEqual(json.loads(run.stdout)['status'], 'failed')

    def test_inventory_refuses_source_overwrite(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)/'source.json'
            p.write_text('{"assets":{},"instances":[]}', encoding='utf-8')
            before = p.read_bytes()
            run = self.run_tool('inventory_control.py', p, '--out', p, '--force')
            self.assertEqual(run.returncode, 1)
            self.assertEqual(p.read_bytes(), before)


if __name__ == '__main__':
    unittest.main(verbosity=2)
