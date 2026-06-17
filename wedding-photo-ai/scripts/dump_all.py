# -*- coding: utf-8 -*-
"""一键导出：把本脚本所在目录下的所有文本文件内容写入一个 txt。
格式：  文件名：<内容>   （文件之间用分隔线隔开）
跳过二进制文件（.pyc/图片/压缩包等）和输出文件自身。
"""
import os

OUT_NAME = "all_files_content.txt"
# 视为二进制、跳过内容读取的扩展名
SKIP_EXT = {
    ".pyc", ".pyo", ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp",
    ".ico", ".zip", ".gz", ".7z", ".rar", ".exe", ".dll", ".pdf",
    ".docx", ".xlsx", ".pptx", ".mp4", ".mov", ".bin",
}


def main():
    base = os.path.dirname(os.path.abspath(__file__))
    out_path = os.path.join(base, OUT_NAME)

    files = sorted(
        f for f in os.listdir(base)
        if os.path.isfile(os.path.join(base, f)) and f != OUT_NAME
    )

    written = 0
    with open(out_path, "w", encoding="utf-8") as o:
        for f in files:
            ext = os.path.splitext(f)[1].lower()
            o.write(f + "：")
            if ext in SKIP_EXT:
                o.write("[二进制文件，已跳过内容]")
            else:
                try:
                    with open(os.path.join(base, f), "r", encoding="utf-8") as fh:
                        o.write("\n" + fh.read())
                    written += 1
                except Exception as e:
                    o.write("[无法以文本读取: %s]" % e)
            o.write("\n\n" + "=" * 60 + "\n\n")

    print("已写入 %d 个文本文件 -> %s" % (written, out_path))


if __name__ == "__main__":
    main()
