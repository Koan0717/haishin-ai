"""exe 版の入口。ふつうは GUI を開く。
  HaishinAI.exe                 → GUI
  HaishinAI.exe --cli run <URL> → コマンド版（動作確認・上級者向け。記録は cli.log に残る）"""
import sys
import traceback

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--cli":
        from haishin_ai.config import app_dir

        if sys.stdout is None or sys.stderr is None:  # 画面の無い exe では記録をファイルへ
            log = open(app_dir() / "cli.log", "w", encoding="utf-8", buffering=1)
            sys.stdout = sys.stdout or log
            sys.stderr = sys.stderr or log
        try:
            from haishin_ai.cli import main
            main(sys.argv[2:])
        except SystemExit:
            raise
        except BaseException:
            traceback.print_exc()
            sys.exit(1)
    else:
        from haishin_ai.gui import main
        main()
