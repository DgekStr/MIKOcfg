"""Опциональная проверка генератора на реальном образце MikoPBX.

Запуск:
  MIKOCFG_SAMPLE_BACKUP_DB=/путь/к/backup_.../cf/conf/mikopbx.db python -m unittest tests.test_sample_backup -v

Файл образца не входит в репозиторий (содержит реальные данные АТС).
"""
from __future__ import annotations

import io
import os
import sqlite3
import tarfile
import unittest

from mikocfg import mikopbx


def _graph() -> dict:
    return {
        "version": 1,
        "nodes": [
            {"id": "n1", "type": "start", "x": 20, "y": 200, "props": {}},
            {"id": "n2", "type": "condition", "x": 280, "y": 160, "props": {"condition": "DID = 4951234567"}},
            {"id": "n3", "type": "ivr", "x": 600, "y": 20, "props": {"items": [{"key": "1", "label": "Продажи"}, {"key": "2", "label": "Оператор"}]}},
            {"id": "n4", "type": "queue", "x": 950, "y": 20, "props": {"name": "Продажи", "timeout": 45, "strategy": "ringall"}},
            {"id": "n5", "type": "extension", "x": 950, "y": 220, "props": {"number": "102", "fullName": "Оператор"}},
            {"id": "n6", "type": "hangup", "x": 1250, "y": 100, "props": {}},
            {"id": "n7", "type": "hangup", "x": 1250, "y": 300, "props": {}},
            {"id": "n8", "type": "playback", "x": 600, "y": 420, "props": {"source": "welcome.mp3"}},
        ],
        "edges": [
            {"id": "e1", "from": "n1", "fromPort": "out", "to": "n2", "toPort": "in"},
            {"id": "e2", "from": "n2", "fromPort": "yes", "to": "n3", "toPort": "in"},
            {"id": "e3", "from": "n2", "fromPort": "no", "to": "n6", "toPort": "in"},
            {"id": "e4", "from": "n3", "fromPort": "1", "to": "n4", "toPort": "in"},
            {"id": "e5", "from": "n3", "fromPort": "2", "to": "n5", "toPort": "in"},
            {"id": "e6", "from": "n4", "fromPort": "out", "to": "n7", "toPort": "in"},
            {"id": "e7", "from": "n3", "fromPort": "0", "to": "n8", "toPort": "in"},
        ],
    }


class SampleBackupTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = os.environ.get("MIKOCFG_SAMPLE_BACKUP_DB", "")
        if not cls.path or not os.path.isfile(cls.path):
            raise unittest.SkipTest("MIKOCFG_SAMPLE_BACKUP_DB не задан или файл образца отсутствует")
        cls.sql = mikopbx.parse_baseline_file(cls.path, "mikopbx.db")
        cls.meta = mikopbx.analyze_baseline(cls.sql)

    def test_sample_parsed(self):
        self.assertEqual(self.meta["tables_count"] >= 31, True)
        self.assertGreaterEqual(len(self.meta["extensions"]), 50)
        for table in mikopbx.REQUIRED_TABLES:
            self.assertIn(table, self.meta["routing_counts"])

    def test_export_is_integrity_checked_and_idempotent(self):
        plan = mikopbx.build_plan(_graph(), 4242, "Тестовая схема", baseline_meta=self.meta, extension_start=7500)
        self.assertEqual(plan["stats"]["ivr_menus"], 1)
        self.assertEqual(plan["stats"]["call_queues"], 1)
        self.assertEqual(plan["stats"]["incoming_routes"], 1)
        self.assertTrue(any("Голосовое сообщение" in w for w in plan["warnings"]))
        for _ in range(2):
            data, filename, stats = mikopbx.generate_mikopbx_backup(self.sql, plan, 4242, "Тестовая схема")
            self.assertTrue(filename.startswith("mikopbx-import-"))
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as tf:
                names = tf.getnames()
                self.assertIn("/cf/conf/mikopbx.db", names)
                self.assertTrue(any(n.endswith("/flist.txt") for n in names))
                self.assertTrue(any(n.endswith("/config.json") for n in names))
                dump = tf.extractfile("/cf/conf/mikopbx.db").read().decode("utf-8")
            con = sqlite3.connect(":memory:")
            con.executescript(dump)
            self.assertEqual(con.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(con.execute("SELECT COUNT(*) FROM m_IvrMenu WHERE description LIKE 'MIKOcfg #4242:%'").fetchone()[0], 1)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM m_CallQueues WHERE description LIKE 'MIKOcfg #4242:%'").fetchone()[0], 1)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM m_IncomingRoutingTable WHERE note LIKE 'MIKOcfg #4242:%'").fetchone()[0], 1)
            self.assertEqual(con.execute("SELECT extension FROM m_IvrMenu WHERE description LIKE 'MIKOcfg #4242:%'").fetchone()[0], "7500")
            self.assertEqual(con.execute("SELECT extension FROM m_CallQueues WHERE description LIKE 'MIKOcfg #4242:%'").fetchone()[0], "7501")
            self.assertEqual(con.execute("SELECT number, extension FROM m_IncomingRoutingTable WHERE note LIKE 'MIKOcfg #4242:%'").fetchone(), ("4951234567", "7500"))
            self.assertEqual(con.execute("SELECT COUNT(*) FROM m_Extensions WHERE number IN ('7500','7501')").fetchone()[0], 2)
            con.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
