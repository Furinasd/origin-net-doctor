"""Emit a two-entry Mihomo fallback group without reading or changing a profile."""
import argparse
import json
import unicodedata


DEFAULT_GROUP = "Origin Auto"
BUILT_INS = {"DIRECT", "GLOBAL", "PASS", "COMPATIBLE", "REJECT", "REJECT-DROP"}


def group(primary: str, backup: str, name: str = DEFAULT_GROUP) -> dict:
    names = (name, primary, backup)
    for value in names:
        if not value.strip() or value.strip() != value or any(
            unicodedata.category(c) == "Cc" for c in value
        ):
            raise ValueError("名称不能为空、包含控制字符或带有首尾空白。")
        if value.upper() in BUILT_INS:
            raise ValueError("请填写实际节点和组名，不能使用内置策略。")
    if len(set(names)) != len(names):
        raise ValueError("优先入口、备用入口和组名必须互不相同。")
    return {
        "name": name,
        "type": "fallback",
        "proxies": [primary, backup],
        "url": "https://www.gstatic.com/generate_204",
        "expected-status": 204,
        "interval": 30,
        "timeout": 5000,
        "lazy": False,
    }


def main():
    parser = argparse.ArgumentParser(description="生成双入口策略组片段，只输出到终端。")
    parser.add_argument("primary", help="已有的优先节点名称")
    parser.add_argument("backup", help="已有的备用节点名称")
    parser.add_argument("--name", default=DEFAULT_GROUP, help="新策略组名称")
    args = parser.parse_args()
    try:
        result = group(args.primary, args.backup, args.name)
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps({"proxy-groups": [result]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
