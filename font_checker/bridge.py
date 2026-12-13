"""Console executable shared by Chrome Native Messaging and MCP stdio."""
import json
import sys


def main():
    args = sys.argv[1:]
    if args and args[0].startswith("chrome-extension://"):
        from .native_host import main as native_main
        native_main(args[0])
    elif args == ["--native-host"]:
        from .native_host import main as native_main
        native_main()
    elif args == ["--mcp"]:
        from .mcp_server import main as mcp_main
        mcp_main()
    elif args == ["--serve"]:
        from .__main__ import main as desktop_main
        desktop_main(["--no-browser"])
    elif args == ["--install-chrome"]:
        from .install import install_chrome
        print(json.dumps(install_chrome(), ensure_ascii=False, indent=2))
    elif args == ["--mcp-config"]:
        from .native_host import handle_message
        print(json.dumps(handle_message({"type": "mcp_config"})["config"], ensure_ascii=False, indent=2))
    else:
        print("PPTFontCheckerBridge: --install-chrome | --mcp-config | --mcp | --serve | --native-host", file=sys.stderr)
        if args:
            raise SystemExit(2)


if __name__ == "__main__":
    main()
