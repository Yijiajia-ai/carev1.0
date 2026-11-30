"""登录 / JWT 鉴权 / 三表权限的接口回归测试。

运行：python -m unittest tests.test_auth_api -v
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient

from care_agent.api import create_app
from care_agent.data import sqlite_db
from care_agent.security.auth import create_access_token

client = TestClient(create_app())
LI = "E20261027001"   # 李奶奶：CG1001 / F001 可访问
WANG = "E20261027002" # 王爷爷：CG1001 / CG1002 / F003 可访问
ZHANG = "E20261027003"# 张奶奶：CG1002 / admin 可访问


def login(username: str, password: str):
    return client.post("/v1/auth/login", json={"username": username, "password": password})


def bearer(token: str) -> dict:
    return {"Authorization": "Bearer " + token}


class AuthApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.liu = login("liu", "123456")
        cls.family1 = login("family1", "123456")
        cls.family3 = login("family3", "123456")
        cls.elder1 = login("elder1", "123456")
        cls.admin = login("admin", "admin123")
        for resp in (cls.liu, cls.family1, cls.family3, cls.elder1, cls.admin):
            assert resp.status_code == 200, resp.text
        cls.t_liu = cls.liu.json()["access_token"]
        cls.t_family1 = cls.family1.json()["access_token"]
        cls.t_family3 = cls.family3.json()["access_token"]
        cls.t_elder1 = cls.elder1.json()["access_token"]
        cls.t_admin = cls.admin.json()["access_token"]

    # ---------- 登录接口 ----------
    def test_01_login_and_three_tables(self):
        body = self.liu.json()
        self.assertEqual(body["token_type"], "Bearer")
        self.assertEqual(body["user"]["user_id"], "CG1001")
        self.assertEqual(body["user"]["role"], "caregiver")
        ids = [e["elder_id"] for e in body["accessible_elders"]]
        self.assertIn(LI, ids)
        self.assertIn(WANG, ids)
        self.assertNotIn(ZHANG, ids)

        conn = sqlite_db._connect()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0], 8)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM elders").fetchone()[0], 3)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM user_elder").fetchone()[0], 8)

    def test_02_bad_credentials(self):
        self.assertEqual(login("liu", "wrong").status_code, 401)
        self.assertEqual(login("nobody", "123456").status_code, 401)

    # ---------- JWT 鉴权 ----------
    def test_03_missing_and_invalid_token(self):
        self.assertEqual(client.get("/v1/auth/me").status_code, 401)
        self.assertEqual(client.get("/v1/ask?query=你好").status_code, 401)
        self.assertEqual(client.get("/v1/auth/me", headers=bearer("not.a.jwt")).status_code, 401)
        tampered = self.t_liu[:-1] + ("A" if self.t_liu[-1] != "A" else "B")
        self.assertEqual(client.get("/v1/auth/me", headers=bearer(tampered)).status_code, 401)
        expired = create_access_token(
            {"user_id": "CG1001", "username": "liu", "role": "caregiver"}, expires_in=-10
        )
        self.assertEqual(client.get("/v1/auth/me", headers=bearer(expired)).status_code, 401)

    def test_04_me(self):
        resp = client.get("/v1/auth/me", headers=bearer(self.t_liu))
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(resp.json()["user"]["user_id"], "CG1001")

    # ---------- 三表联查权限 ----------
    def test_05_elder_access_by_relation(self):
        self.assertEqual(client.get(f"/v1/elders/{LI}", headers=bearer(self.t_liu)).status_code, 200)
        self.assertEqual(client.get(f"/v1/elders/{WANG}", headers=bearer(self.t_liu)).status_code, 200)
        self.assertEqual(client.get(f"/v1/elders/{ZHANG}", headers=bearer(self.t_liu)).status_code, 403)

        self.assertEqual(client.get(f"/v1/elders/{LI}", headers=bearer(self.t_family1)).status_code, 200)
        self.assertEqual(client.get(f"/v1/elders/{WANG}", headers=bearer(self.t_family1)).status_code, 403)
        # F003 已从 user_elder 表绑定王爷爷，不再依赖 rbac.py 的硬编码表
        self.assertEqual(client.get(f"/v1/elders/{WANG}", headers=bearer(self.t_family3)).status_code, 200)
        self.assertEqual(client.get(f"/v1/elders/{LI}", headers=bearer(self.t_elder1)).status_code, 200)
        self.assertEqual(client.get(f"/v1/elders/{WANG}", headers=bearer(self.t_elder1)).status_code, 403)
        self.assertEqual(client.get(f"/v1/elders/{ZHANG}", headers=bearer(self.t_admin)).status_code, 200)

    def test_06_health_access_and_audit_admin_only(self):
        self.assertEqual(client.get(f"/v1/elders/{LI}/health", headers=bearer(self.t_liu)).status_code, 200)
        self.assertEqual(client.get(f"/v1/elders/{ZHANG}/health", headers=bearer(self.t_liu)).status_code, 403)
        self.assertEqual(client.get("/v1/audit", headers=bearer(self.t_admin)).status_code, 200)
        self.assertEqual(client.get("/v1/audit", headers=bearer(self.t_family1)).status_code, 403)

    # ---------- 业务接口 ----------
    def test_07_ask_with_jwt(self):
        resp = client.post("/v1/ask", headers=bearer(self.t_liu), json={
            "query": "李奶奶今天适合外出活动吗", "elder_id": LI, "channel": "backend",
            "actor_id": "F001", "role": "family",  # 自报身份必须被 JWT 覆盖
        })
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertEqual(body["actor_id"], "CG1001")
        self.assertEqual(body["role"], "caregiver")
        self.assertTrue(body.get("text"))

        denied = client.post("/v1/ask", headers=bearer(self.t_liu), json={
            "query": "张奶奶的情况", "elder_id": ZHANG,
        })
        self.assertEqual(denied.status_code, 403)

    def test_08_write_action_operator_guard(self):
        url = "/v1/activities/ACT20261027003/actions"
        ok = client.post(url, headers=bearer(self.t_liu), json={
            "elder_id": LI, "action": "register", "operator_id": "CG1001",
            "reason": "回归测试报名",
        })
        self.assertEqual(ok.status_code, 200, ok.text)
        fake = client.post(url, headers=bearer(self.t_liu), json={
            "elder_id": LI, "action": "register", "operator_id": "AD9001", "reason": "冒用",
        })
        self.assertEqual(fake.status_code, 403)
        no_write = client.post(url, headers=bearer(self.t_family1), json={
            "elder_id": LI, "action": "register", "operator_id": "F001", "reason": "家属报名",
        })
        self.assertEqual(no_write.status_code, 403)
        cross = client.post(url, headers=bearer(self.t_family1), json={
            "elder_id": WANG, "action": "register", "operator_id": "F001", "reason": "越权",
        })
        self.assertEqual(cross.status_code, 403)


if __name__ == "__main__":
    unittest.main(verbosity=2)
