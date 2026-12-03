"""
Recursively discover PDF files and compute output paths.
"""
import os
from dataclasses import dataclass
from typing import List
from config import PathConfig


@dataclass
class PDFFilePair:
    input_path: str
    output_path: str
    filename: str


def discover_pdfs(path_config: PathConfig) -> List[PDFFilePair]:
    """Walk input folder, return input→output path pairs."""
    os.makedirs(path_config.input_folder, exist_ok=True)
    os.makedirs(path_config.output_folder, exist_ok=True)

    pairs = []

    for root, dirs, files in os.walk(path_config.input_folder):
        for filename in files:
            if not filename.lower().endswith(".pdf"):
                continue

            input_path = os.path.join(root, filename)
            relative_folder = os.path.relpath(root, path_config.input_folder)

            if relative_folder == ".":
                output_subfolder = path_config.output_folder
            else:
                output_subfolder = os.path.join(
                    path_config.output_folder, relative_folder
                )

            output_path = os.path.join(output_subfolder, filename)

            pairs.append(PDFFilePair(
                input_path=input_path,
                output_path=output_path,
                filename=filename
            ))

    return pairs


