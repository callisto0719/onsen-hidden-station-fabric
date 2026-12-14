#!/usr/bin/env python3
"""Fabric容量の日常操作（suspend / resume / status）。

ARM REST API (Microsoft.Fabric/capacities) を使う再利用モジュール兼CLI。
deploy.py からは関数として import できる。

前提:
  - `az login` 済み（Entra IDユーザー、MFAあり）
  - 容量に対する RBAC 権限（Contributor 以上を想定）
  - 依存: azure-identity, requests

使い方:
  python3 fabric_ops.py status  --config config.json
  python3 fabric_ops.py resume  --config config.json
  python3 fabric_ops.py suspend --config config.json
  # config を使わず直接指定も可
  python3 fabric_ops.py status --subscription-id <id> \
      --resource-group rg-fabric-onsen --capacity-name fabriconsen01
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import requests

ARM_BASE = "https://management.azure.com"
API_VERSION = "2023-11-01"


def get_arm_token() -> str:
    """DefaultAzureCredential（az login 連携）で ARM トークンを取得する。"""
    from azure.identity import DefaultAzureCredential

    credential = DefaultAzureCredential()
    return credential.get_token("https://management.azure.com/.default").token


def capacity_url(subscription_id: str, resource_group: str, capacity_name: str) -> str:
    return (
        f"{ARM_BASE}/subscriptions/{subscription_id}"
        f"/resourceGroups/{resource_group}"
        f"/providers/Microsoft.Fabric/capacities/{capacity_name}"
    )


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def get_capacity_state(subscription_id, resource_group, capacity_name, token=None) -> str:
    """容量の state（例: Active / Paused）を返す。"""
    token = token or get_arm_token()
    resp = requests.get(
        capacity_url(subscription_id, resource_group, capacity_name),
        params={"api-version": API_VERSION},
        headers=_headers(token),
        timeout=60,
    )
    resp.raise_for_status()
    return resp.json().get("properties", {}).get("state", "Unknown")


def _post_action(subscription_id, resource_group, capacity_name, action, token=None):
    token = token or get_arm_token()
    resp = requests.post(
        f"{capacity_url(subscription_id, resource_group, capacity_name)}/{action}",
        params={"api-version": API_VERSION},
        headers=_headers(token),
        timeout=60,
    )
    # 202 Accepted（非同期）または 200/204 を成功とみなす
    if resp.status_code not in (200, 202, 204):
        resp.raise_for_status()
    return resp


def wait_for_state(subscription_id, resource_group, capacity_name, target,
                   token=None, timeout_sec=600, interval_sec=15) -> str:
    """state が target になるまでポーリングする。"""
    token = token or get_arm_token()
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        state = get_capacity_state(subscription_id, resource_group, capacity_name, token)
        print(f"  capacity state: {state}")
        if state == target:
            return state
        time.sleep(interval_sec)
    raise TimeoutError(f"capacity did not reach state={target} within {timeout_sec}s")


def resume_capacity(subscription_id, resource_group, capacity_name,
                    token=None, wait=True) -> str:
    """容量を再開する。すでに Active なら何もしない（冪等）。"""
    token = token or get_arm_token()
    state = get_capacity_state(subscription_id, resource_group, capacity_name, token)
    if state == "Active":
        print(f"capacity {capacity_name} is already Active")
        return state
    print(f"resuming capacity {capacity_name} (state={state}) ...")
    _post_action(subscription_id, resource_group, capacity_name, "resume", token)
    if wait:
        return wait_for_state(subscription_id, resource_group, capacity_name,
                              "Active", token)
    return state


def suspend_capacity(subscription_id, resource_group, capacity_name,
                     token=None, wait=True) -> str:
    """容量を一時停止する（課金停止）。すでに Paused なら何もしない（冪等）。"""
    token = token or get_arm_token()
    state = get_capacity_state(subscription_id, resource_group, capacity_name, token)
    if state == "Paused":
        print(f"capacity {capacity_name} is already Paused")
        return state
    print(f"suspending capacity {capacity_name} (state={state}) ...")
    _post_action(subscription_id, resource_group, capacity_name, "suspend", token)
    if wait:
        return wait_for_state(subscription_id, resource_group, capacity_name,
                              "Paused", token)
    return state


def load_config(path: str | None) -> dict:
    if not path:
        return {}
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["status", "resume", "suspend"])
    parser.add_argument("--config", help="config.json のパス")
    parser.add_argument("--subscription-id")
    parser.add_argument("--resource-group")
    parser.add_argument("--capacity-name")
    parser.add_argument("--no-wait", action="store_true", help="状態遷移を待たない")
    args = parser.parse_args(argv)

    config = load_config(args.config)
    subscription_id = args.subscription_id or config.get("subscription_id")
    resource_group = args.resource_group or config.get("resource_group")
    capacity_name = args.capacity_name or config.get("capacity_name")
    if not (subscription_id and resource_group and capacity_name):
        parser.error("subscription_id / resource_group / capacity_name が必要です"
                     "（--config か個別オプションで指定）")

    if args.action == "status":
        state = get_capacity_state(subscription_id, resource_group, capacity_name)
        print(f"{capacity_name}: {state}")
    elif args.action == "resume":
        resume_capacity(subscription_id, resource_group, capacity_name,
                        wait=not args.no_wait)
    elif args.action == "suspend":
        suspend_capacity(subscription_id, resource_group, capacity_name,
                         wait=not args.no_wait)
    return 0


if __name__ == "__main__":
    sys.exit(main())
