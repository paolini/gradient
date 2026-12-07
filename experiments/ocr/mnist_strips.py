"""Esperimento: lettura della matricola scritta a mano con TrOCR.

Compone matricole sintetiche di 6 cifre MNIST, scritte di seguito e dentro caselle
stampate, e misura quante ne legge il modello. Non fa parte del codice in esecuzione.

    uv run python mnist_strips.py microsoft/trocr-base-handwritten 60 --digits
"""
import argparse
import random
import time
from pathlib import Path

import numpy as np
import torch
from datasets import load_dataset
from PIL import Image, ImageDraw
from transformers import TrOCRProcessor, VisionEncoderDecoderModel

parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
parser.add_argument("model", help="modello Hugging Face, per esempio microsoft/trocr-base-handwritten")
parser.add_argument("count", type=int, nargs="?", default=100, help="matricole per configurazione")
parser.add_argument("--digits", action="store_true", help="ammette soltanto cifre in uscita e usa la beam search (4)")
parser.add_argument("--samples", type=Path, help="cartella in cui salvare la prima immagine di ogni configurazione")
parser.add_argument("--threads", type=int, default=4)
args = parser.parse_args()

torch.set_num_threads(args.threads)
dataset = load_dataset("ylecun/mnist", split="test")
rng = random.Random(0)


def strip(indices: list[int], boxes: bool) -> Image.Image:
    """Cifre MNIST invertite (nero su bianco), 34 px ciascuna, in celle da 40 px."""
    cell, pad, size = 40, 6, 34
    image = Image.new("L", (len(indices) * cell + 2 * pad, cell + 2 * pad), 255)
    draw = ImageDraw.Draw(image)
    for position, index in enumerate(indices):
        source = np.array(dataset[index]["image"])
        digit = Image.fromarray(255 - source).resize((size, size))
        x = pad + position * cell
        if boxes:
            draw.rectangle([x, pad, x + cell, pad + cell], outline=120, width=1)
        # La cifra originale fa da maschera: il fondo della casella resta visibile.
        image.paste(digit, (x + 3, pad + 3), Image.fromarray(source).resize((size, size)))
    return image.convert("RGB")


processor = TrOCRProcessor.from_pretrained(args.model)
model = VisionEncoderDecoderModel.from_pretrained(args.model).eval()
tokenizer = processor.tokenizer
allowed = [token for token in range(len(tokenizer)) if tokenizer.decode([token]).strip().isdigit()] + [tokenizer.eos_token_id]
options = {"prefix_allowed_tokens_fn": lambda batch, ids: allowed, "num_beams": 4} if args.digits else {}

for boxes in (False, True):
    exact = digits = 0
    start = time.time()
    for n in range(args.count):
        indices = [rng.randrange(len(dataset)) for _ in range(6)]
        truth = "".join(str(dataset[index]["label"]) for index in indices)
        image = strip(indices, boxes)
        if n == 0 and args.samples:
            args.samples.mkdir(parents=True, exist_ok=True)
            image.save(args.samples / f"sample_{'boxes' if boxes else 'plain'}.png")
        with torch.no_grad():
            output = model.generate(processor(images=image, return_tensors="pt").pixel_values, max_new_tokens=12, **options)
        text = processor.batch_decode(output, skip_special_tokens=True)[0]
        guess = "".join(char for char in text if char.isdigit())
        exact += guess == truth
        digits += sum(a == b for a, b in zip(guess, truth)) if len(guess) == len(truth) else 0
        if n < 5:
            print(f"  {truth} -> {text!r}")
    elapsed = time.time() - start
    print(f"{args.model} caselle={boxes}: esatte {exact}/{args.count}, cifre {digits}/{6 * args.count}, {elapsed / args.count:.2f} s/immagine")
