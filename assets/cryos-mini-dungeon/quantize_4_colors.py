#!/usr/bin/env python3
"""
Quantize a pixel-art PNG to four colors while preserving transparency.

Usage:
    python quantize_4_colors.py input.png output.png
"""
import argparse
from PIL import Image

def quantize_png(input_path: str, output_path: str) -> None:
    source = Image.open(input_path).convert("RGBA")
    rgb = source.convert("RGB")

    # Median-cut palette quantization to exactly four palette entries.
    quantized = rgb.quantize(colors=4, method=Image.Quantize.MEDIANCUT)
    result_rgb = quantized.convert("RGB")

    # Keep fully/partially transparent pixels transparent with their original alpha.
    result = result_rgb.convert("RGBA")
    result.putalpha(source.getchannel("A"))
    result.save(output_path)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Quantize a PNG to four colors.")
    parser.add_argument("input", help="Input PNG path")
    parser.add_argument("output", help="Output PNG path")
    args = parser.parse_args()
    quantize_png(args.input, args.output)
