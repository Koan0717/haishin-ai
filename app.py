"""exe 版の入口。ふつうは GUI を開く。
  HaishinAI.exe                 → GUI
  HaishinAI.exe --cli run <URL> → コマンド版（動作確認・上級者向け）"""
import sys

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--cli":
        from haishin_ai.cli import main
        main(sys.argv[2:])
    else:
        from haishin_ai.gui import main
        main()
