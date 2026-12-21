""".docx 文件读写工具。"""

from io import BytesIO
from pathlib import Path
from typing import List, Union

from docx import Document


class DocxIO:
    """提供 .docx 文件的读取与写入能力。"""

    @staticmethod
    def read_docx(source: Union[str, Path, bytes, BytesIO]) -> str:
        """读取 .docx 文件，返回纯文本内容。

        段落之间用空行（双换行）分隔，与写回时的分段约定对称，
        避免上传再下载时相邻段落被合并。
        """
        if isinstance(source, (str, Path)):
            doc = Document(str(source))
        elif isinstance(source, bytes):
            doc = Document(BytesIO(source))
        elif isinstance(source, BytesIO):
            doc = Document(source)
        else:
            raise TypeError(f"不支持的 source 类型：{type(source)}")

        paragraphs = [p.text for p in doc.paragraphs]
        # 过滤掉完全为空的尾部段落
        while paragraphs and paragraphs[-1].strip() == "":
            paragraphs.pop()
        return "\n\n".join(paragraphs)

    @staticmethod
    def write_docx(text: str, output_path: Union[str, Path]) -> None:
        """将文本写入 .docx 文件。

        按连续空行分段，每段写入一个段落。
        """
        doc = Document()
        for para in DocxIO.paragraphs(text):
            doc.add_paragraph(para)
        doc.save(str(output_path))

    @staticmethod
    def to_bytes(text: str) -> bytes:
        """将文本转换为 .docx 字节流，用于 Streamlit 下载。"""
        doc = Document()
        for para in DocxIO.paragraphs(text):
            doc.add_paragraph(para)
        bio = BytesIO()
        doc.save(bio)
        bio.seek(0)
        return bio.getvalue()

    @staticmethod
    def paragraphs(text: str) -> List[str]:
        """按空行切分文本为段落列表。"""
        if not text.strip():
            return []
        # 使用双换行作为段落分隔，保留段落内部单换行
        blocks = text.split("\n\n")
        result = []
        for block in blocks:
            # 将段落内部的单换行替换为空格，避免 docx 中出现过多空行
            cleaned = " ".join(line.strip() for line in block.splitlines() if line.strip())
            if cleaned:
                result.append(cleaned)
        return result
