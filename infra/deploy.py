#!/usr/bin/env python3
"""穴場温泉ランキング Fabric 環境構築スクリプト。

手順（冪等: 名前で既存を検索して再利用する）:
  1. 容量 resume
  2. テナント設定の有効化（地図 / Azure Maps 系。反映まで最大15分程度）
  3. ワークスペース作成（容量割当）
  4. Lakehouse 作成
  5. CSV アップロード（OneLake Files/）
  6. Notebook 作成（notebooks/ のコードを fabricGitSource 定義として投入）
  7. Notebook 実行（Job Scheduler、完了待ち）
  8. セマンティックモデル作成（Direct Lake）
  9. Power BI レポート投入（PBIR 雛形がある場合のみ。なければスキップ表示）
 10. finally で容量 suspend（失敗時も課金を止める）

前提:
  - `az login` 済み（Entra ID ユーザー、MFA あり）。Fabric 管理者ロール必須
    （テナント設定変更のため）。
  - 容量は capacity.bicep で作成済み、または既存容量を流用。
  - 入力 CSV は scripts/fetch_*.py で生成済み（リポジトリ直下に配置）。
  - 依存: azure-identity, azure-storage-file-datalake, requests

使い方:
  cp config.example.json config.json   # subscription_id 等を自分の値に
  python3 deploy.py --config config.json --dry-run   # 手順表示のみ
  python3 deploy.py --config config.json
  python3 deploy.py --config config.json --keep-running  # 最後に suspend しない
"""
from __future__ import annotations

import argparse
import base64
import json
import sys
import time
from pathlib import Path

import requests

import fabric_ops

FABRIC_BASE = "https://api.fabric.microsoft.com/v1"
REPO_ROOT = Path(__file__).resolve().parent.parent


class FabricClient:
    def __init__(self, dry_run: bool = False):
        self.dry_run = dry_run
        self._token = None

    @property
    def token(self) -> str:
        if self._token is None:
            from azure.identity import DefaultAzureCredential

            credential = DefaultAzureCredential()
            self._token = credential.get_token(
                "https://api.fabric.microsoft.com/.default").token
        return self._token

    def request(self, method: str, path: str, json_body=None, **kwargs):
        url = f"{FABRIC_BASE}{path}"
        if self.dry_run:
            print(f"  [dry-run] {method} {url}"
                  + (f" body={json.dumps(json_body, ensure_ascii=False)[:200]}"
                     if json_body else ""))
            return None
        resp = requests.request(
            method, url, json=json_body,
            headers={"Authorization": f"Bearer {self.token}",
                     "Content-Type": "application/json"},
            timeout=120, **kwargs)
        if resp.status_code == 202:  # LRO: Location をポーリング
            return self._poll_lro(resp)
        resp.raise_for_status()
        return resp.json() if resp.content else {}

    def _poll_lro(self, resp, timeout_sec=900, interval_sec=10):
        location = resp.headers.get("Location")
        if not location:
            return {}
        deadline = time.time() + timeout_sec
        while time.time() < deadline:
            poll = requests.get(
                location,
                headers={"Authorization": f"Bearer {self.token}"}, timeout=60)
            if poll.status_code == 200:
                body = poll.json() if poll.content else {}
                status = body.get("status")
                if status in (None, "Succeeded"):
                    # 完了後、結果は Location + /result の場合がある
                    result = requests.get(
                        location.rstrip("/") + "/result",
                        headers={"Authorization": f"Bearer {self.token}"},
                        timeout=60)
                    return result.json() if result.ok and result.content else body
                if status == "Failed":
                    raise RuntimeError(f"LRO failed: {body}")
            time.sleep(interval_sec)
        raise TimeoutError("LRO did not complete in time")


def find_by_name(items, name):
    for item in items or []:
        if item.get("displayName") == name:
            return item
    return None


def enable_tenant_settings(client: FabricClient, names):
    print("== テナント設定の有効化 ==")
    # 有効化済みの設定は更新しない（適用範囲などの既存構成を上書きしないため）
    enabled = set()
    if not client.dry_run:
        try:
            settings = client.request("GET", "/admin/tenantsettings")
            enabled = {s["settingName"] for s in settings.get("tenantSettings", [])
                       if s.get("enabled")}
        except requests.HTTPError as exc:
            print(f"    警告: 現在の設定を取得できません ({exc})")
    changed = False
    for name in names:
        if name in enabled:
            print(f"  {name}: 有効化済み（変更なし）")
            continue
        changed = True
        print(f"  {name}: enabled=true")
        try:
            client.request("POST", f"/admin/tenantsettings/{name}/update",
                           {"enabled": True})
        except requests.HTTPError as exc:
            # 設定名はテナントにより異なる場合がある。List API で要確認。
            print(f"    警告: {name} の更新に失敗 ({exc})。"
                  "GET /v1/admin/tenantsettings で実名を確認してください。")
    if changed:
        print("  注意: 反映まで最大15分程度かかる場合があります。")


def ensure_workspace(client: FabricClient, config, capacity_id):
    print("== ワークスペース ==")
    name = config["workspace_name"]
    if not client.dry_run:
        existing = find_by_name(
            client.request("GET", "/workspaces").get("value"), name)
        if existing:
            print(f"  既存を再利用: {name} ({existing['id']})")
            return existing["id"]
    created = client.request("POST", "/workspaces",
                             {"displayName": name, "capacityId": capacity_id})
    ws_id = "<dry-run-workspace-id>" if client.dry_run else created["id"]
    print(f"  作成: {name} ({ws_id})")
    return ws_id


def ensure_item(client: FabricClient, workspace_id, item_type, name,
                create_path, create_body):
    if not client.dry_run:
        items = client.request(
            "GET", f"/workspaces/{workspace_id}/items?type={item_type}").get("value")
        existing = find_by_name(items, name)
        if existing:
            print(f"  既存を再利用: {item_type} {name} ({existing['id']})")
            return existing["id"]
    created = client.request("POST", create_path, create_body)
    item_id = f"<dry-run-{item_type}-id>" if client.dry_run else created["id"]
    print(f"  作成: {item_type} {name} ({item_id})")
    return item_id


def upload_csvs(config, workspace_id, lakehouse_id, dry_run):
    print("== CSV アップロード (OneLake Files/) ==")
    for filename in config.get("upload_files", []):
        local = REPO_ROOT / filename
        print(f"  {filename} -> Files/{filename}")
        if dry_run:
            if not local.exists():
                print(f"    [dry-run] 注意: ローカルに {local} がありません"
                      "（scripts/fetch_*.py で生成）")
            continue
        if not local.exists():
            raise FileNotFoundError(
                f"{local} がありません。scripts/fetch_*.py で生成してください。")
        from azure.identity import DefaultAzureCredential
        from azure.storage.filedatalake import DataLakeServiceClient

        service = DataLakeServiceClient(
            account_url="https://onelake.dfs.fabric.microsoft.com",
            credential=DefaultAzureCredential())
        file_system = service.get_file_system_client(workspace_id)
        directory = file_system.get_directory_client(f"{lakehouse_id}/Files")
        file_client = directory.get_file_client(filename)
        with open(local, "rb") as fh:
            file_client.upload_data(fh, overwrite=True)


def _meta_block(metadata: dict) -> str:
    """fabricGitSource の METADATA ブロックを組み立てる。"""
    body = json.dumps(metadata, ensure_ascii=False, indent=2)
    return "\n".join(["# METADATA ********************", ""]
                     + [f"# META {line}" for line in body.splitlines()])


def notebook_source(code: str, workspace_id, lakehouse_id, lakehouse_name) -> str:
    """コードを1セルの Notebook ソースにし、既定の Lakehouse を紐付ける。"""
    header = _meta_block({
        "kernel_info": {"name": "synapse_pyspark"},
        "dependencies": {"lakehouse": {
            "default_lakehouse": lakehouse_id,
            "default_lakehouse_name": lakehouse_name,
            "default_lakehouse_workspace_id": workspace_id,
        }},
    })
    footer = _meta_block({"language": "python",
                          "language_group": "synapse_pyspark"})
    return "\n\n".join(["# Fabric notebook source", header,
                        "# CELL ********************",
                        code.strip(), footer]) + "\n"


def notebook_definition(code_path: Path, workspace_id, lakehouse_id,
                        lakehouse_name) -> dict:
    """notebooks/*.py を fabricGitSource 定義に変換する。"""
    content = notebook_source(code_path.read_text(encoding="utf-8"),
                              workspace_id, lakehouse_id, lakehouse_name)
    return {
        "format": "fabricGitSource",
        "parts": [{
            "path": "notebook-content.py",
            "payload": base64.b64encode(content.encode("utf-8")).decode("ascii"),
            "payloadType": "InlineBase64",
        }],
    }


def ensure_notebook(client: FabricClient, workspace_id, name, definition):
    """Notebook を作成する。既存なら定義をローカルのコードで更新する。"""
    if not client.dry_run:
        items = client.request(
            "GET", f"/workspaces/{workspace_id}/items?type=Notebook").get("value")
        existing = find_by_name(items, name)
        if existing:
            client.request(
                "POST",
                f"/workspaces/{workspace_id}/notebooks/{existing['id']}"
                "/updateDefinition", {"definition": definition})
            print(f"  既存の定義を更新: Notebook {name} ({existing['id']})")
            return existing["id"]
    return ensure_item(client, workspace_id, "Notebook", name,
                       f"/workspaces/{workspace_id}/notebooks",
                       {"displayName": name, "definition": definition})


def run_notebook(client: FabricClient, workspace_id, notebook_id, name,
                 timeout_sec=1800, interval_sec=20):
    print(f"  実行: {name}")
    if client.dry_run:
        client.request(
            "POST",
            f"/workspaces/{workspace_id}/items/{notebook_id}"
            "/jobs/instances?jobType=RunNotebook", {})
        return
    resp = requests.post(
        f"{FABRIC_BASE}/workspaces/{workspace_id}/items/{notebook_id}"
        "/jobs/instances?jobType=RunNotebook",
        json={},
        headers={"Authorization": f"Bearer {client.token}",
                 "Content-Type": "application/json"},
        timeout=120)
    resp.raise_for_status()
    location = resp.headers.get("Location")
    if not location:
        print("    実行開始（Location ヘッダなし、完了待ちをスキップ）")
        return
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        poll = requests.get(location,
                            headers={"Authorization": f"Bearer {client.token}"},
                            timeout=60)
        poll.raise_for_status()
        status = poll.json().get("status")
        print(f"    status: {status}")
        if status == "Completed":
            return
        if status in ("Failed", "Cancelled", "Deduped"):
            raise RuntimeError(f"Notebook {name} finished with status={status}")
        time.sleep(interval_sec)
    raise TimeoutError(f"Notebook {name} did not complete in time")


def ensure_semantic_model(client: FabricClient, config, workspace_id, lakehouse_id):
    print("== セマンティックモデル ==")
    name = config.get("semantic_model_name", "station_onsen_model")
    table_url = (f"https://onelake.dfs.fabric.microsoft.com/{workspace_id}/"
                 f"{lakehouse_id}/Tables/station_onsen_scored")
    return ensure_item(
        client, workspace_id, "SemanticModel", name,
        f"/workspaces/{workspace_id}/semanticModels",
        {"displayName": name,
         "creationPayload": {"oneLakeTables": [table_url]}})


def deploy_report(client: FabricClient, config, workspace_id, semantic_model_id):
    print("== Power BI レポート ==")
    template_dir = REPO_ROOT / config.get("report_template_dir",
                                          "infra/report-template")
    if not template_dir.is_dir():
        print(f"  PBIR 雛形 ({template_dir}) がないためスキップします。")
        print("  既存レポートを getDefinition?format=PBIR で取得して雛形化し、"
              "semanticmodelid を差し替えて再投入してください"
              "（infra/README.md 参照）。")
        return None
    parts = []
    for path in sorted(template_dir.rglob("*")):
        if path.is_file():
            payload = path.read_bytes()
            # definition.pbir 内のセマンティックモデル参照を差し替える
            if path.name == "definition.pbir":
                text = payload.decode("utf-8").replace(
                    "<semantic-model-id>", semantic_model_id)
                payload = text.encode("utf-8")
            parts.append({
                "path": str(path.relative_to(template_dir)),
                "payload": base64.b64encode(payload).decode("ascii"),
                "payloadType": "InlineBase64",
            })
    name = config.get("report_name", "onsen_map")
    return ensure_item(
        client, workspace_id, "Report", name,
        f"/workspaces/{workspace_id}/reports",
        {"displayName": name,
         "definition": {"format": "PBIR", "parts": parts}})


def resolve_capacity_id(client: FabricClient, config) -> str:
    """Fabric API の容量一覧から capacityId（GUID）を取得する。"""
    if client.dry_run:
        return "<dry-run-capacity-id>"
    name = config["capacity_name"]
    capacity = find_by_name(client.request("GET", "/capacities").get("value"), name)
    if capacity is None:
        raise RuntimeError(f"容量 {name} が Fabric の容量一覧にありません。"
                           "容量管理者の権限があるか確認してください。")
    return capacity["id"]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=str(Path(__file__).parent / "config.json"))
    parser.add_argument("--dry-run", action="store_true",
                        help="実行せず手順を表示する")
    parser.add_argument("--keep-running", action="store_true",
                        help="最後に容量を suspend しない")
    parser.add_argument("--skip-notebook-run", action="store_true",
                        help="Notebook 作成のみで実行しない")
    args = parser.parse_args(argv)

    config_path = Path(args.config)
    if not config_path.exists():
        # dry-run では example でも手順表示できるようにする
        example = Path(__file__).parent / "config.example.json"
        if args.dry_run and example.exists():
            print(f"config {config_path} がないため {example.name} で dry-run します。")
            config_path = example
        else:
            parser.error(f"config がありません: {config_path}"
                         "（config.example.json をコピーして編集）")
    config = json.loads(config_path.read_text(encoding="utf-8"))
    dry_run = args.dry_run
    client = FabricClient(dry_run=dry_run)

    try:
        print("== 容量 resume ==")
        if dry_run:
            print(f"  [dry-run] resume {config['capacity_name']}"
                  f" (rg={config['resource_group']})")
        else:
            fabric_ops.resume_capacity(config["subscription_id"],
                                       config["resource_group"],
                                       config["capacity_name"])
        enable_tenant_settings(client, config.get("tenant_settings", []))
        capacity_id = resolve_capacity_id(client, config)
        workspace_id = ensure_workspace(client, config, capacity_id)

        print("== Lakehouse ==")
        lakehouse_id = ensure_item(
            client, workspace_id, "Lakehouse", config["lakehouse_name"],
            f"/workspaces/{workspace_id}/lakehouses",
            {"displayName": config["lakehouse_name"]})

        upload_csvs(config, workspace_id, lakehouse_id, dry_run)

        print("== Notebook 作成 ==")
        notebook_ids = []
        for nb in config.get("notebooks", []):
            code_path = REPO_ROOT / nb["path"]
            if not code_path.exists():
                print(f"  警告: {code_path} がないため {nb['name']} をスキップ")
                continue
            nb_id = ensure_notebook(
                client, workspace_id, nb["name"],
                notebook_definition(code_path, workspace_id, lakehouse_id,
                                    config["lakehouse_name"]))
            notebook_ids.append((nb["name"], nb_id))

        if args.skip_notebook_run:
            print("== Notebook 実行: --skip-notebook-run のためスキップ ==")
        else:
            print("== Notebook 実行 ==")
            for name, nb_id in notebook_ids:
                run_notebook(client, workspace_id, nb_id, name)

        semantic_model_id = ensure_semantic_model(
            client, config, workspace_id, lakehouse_id)
        deploy_report(client, config, workspace_id, semantic_model_id)
        print("完了しました。")
        return 0
    finally:
        if args.keep_running:
            print("== 容量は稼働したままにします（--keep-running） ==")
            print("   使い終わったら fabric_ops.py suspend で課金を止めてください。")
        elif dry_run:
            print("== [dry-run] finally: 容量 suspend ==")
        else:
            print("== 容量 suspend（課金停止） ==")
            fabric_ops.suspend_capacity(config["subscription_id"],
                                        config["resource_group"],
                                        config["capacity_name"])


if __name__ == "__main__":
    sys.exit(main())
