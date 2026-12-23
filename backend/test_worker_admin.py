"""Workers directory transport must preserve complete, bounded reconciliation."""
import ast
import asyncio
import json
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import admin_identity


class WorkerDirectoryTests(unittest.TestCase):
    def run_directory(self, count=101, *, changed=False, status=200):
        tree = ast.parse(Path(__file__).with_name('cloudflare_main.py').read_text())
        node = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'synchronize_admin_directory')
        calls = []
        async def fetch(url, **kwargs):
            self.assertEqual(kwargs['redirect'], 'manual')
            calls.append(url)
            if url.endswith('/count'):
                body = {'total_count': count + int(changed and len(calls) > 1)}
            else:
                offset = 100 if 'offset=100&' in url else 0
                body = [{'id': str(i)} for i in range(offset, min(offset + 100, count))]
            async def text(): return json.dumps(body)
            return SimpleNamespace(status=status, text=text)
        namespace = {'asyncio': asyncio, 'os': os, 'json': json, 'worker_fetch': fetch}
        exec(compile(ast.Module(body=[node], type_ignores=[]), 'worker-directory', 'exec'), namespace)
        def synchronize(engine, directory, **kwargs):
            self.assertEqual(engine, 'test-engine')
            self.assertEqual(kwargs['max_users'], 10_000)
            rows = []
            for offset in range(0, directory.count(), 100):
                rows.extend(directory.page(offset, 100))
            self.assertEqual(len(rows), count)
            return {'count': count}
        with patch.dict(os.environ, {'CLERK_SECRET_KEY': 'test-only'}), patch.dict('sys.modules', {'main': SimpleNamespace(engine='test-engine')}), patch.object(admin_identity, 'synchronize', side_effect=synchronize) as sync:
            result = asyncio.run(namespace['synchronize_admin_directory']())
            self.assertEqual(sync.call_count, 1)
            return result

    def test_complete_pages_reconcile(self):
        self.assertEqual(self.run_directory(), {'count': 101})
        self.assertEqual(self.run_directory(0), {'count': 0})

    def test_changed_snapshot_never_reconciles(self):
        with self.assertRaises(ValueError): self.run_directory(changed=True)

    def test_provider_errors_and_oversized_directory_fail_closed(self):
        with self.assertRaises(RuntimeError): self.run_directory(status=302)
        with self.assertRaises(ValueError): self.run_directory(10_001)


if __name__ == '__main__':
    unittest.main()
