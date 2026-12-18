"""Speech recognition of a whole file or of live pieces with GigaAM v4 (6.0).

A file is cut where nobody speaks by GigaAM's own small voice detector (vad.ckpt, 5 MB, next to the models), then the
pieces go through the model in batches. v4 and Multilingual v2 have two heads; we run only "e2e", the one that writes
punctuation, capitals and digits.

If the Apple GPU cannot run something the model needs, the work is redone on the CPU and stays there until the app
restarts: slower, never lost.
"""
import logging

HEAD = "e2e"
log = logging.getLogger("dictum.asr")
gpu_failed = False             # the Apple GPU failed once in this run: models load on the CPU from now on


def release_device_memory(device):
    """Give the GPU's cached blocks back. PyTorch's Apple-GPU allocator keeps every block it ever
    handed out; over a thousand batches of different lengths that cache outgrew a 16 GB Mac."""
    import torch
    kind = getattr(device, "type", str(device))
    try:
        if kind == "mps" and hasattr(torch, "mps"):
            torch.mps.empty_cache()
        elif kind == "cuda":
            torch.cuda.empty_cache()
    except RuntimeError:           # housekeeping must never cost a transcription
        log.warning("Could not release the GPU's cache", exc_info=True)


def batches_by_length(chunks, batch_size):
    """Indices of the chunks grouped into batches of similar length, longest first: less padding,
    fewer distinct buffer sizes for the allocator. The caller restores the original order."""
    order = sorted(range(len(chunks)), key=lambda i: len(chunks[i]), reverse=True)
    return [order[i:i + batch_size] for i in range(0, len(order), batch_size)]


def _run_batch(model, chunks):
    """[text] for one batch of waveforms."""
    import torch
    from gigaam.utils import AudioDataset
    wav_pad, wav_lens = AudioDataset.collate(chunks)
    device = model._device
    # The model computes its features in 32-bit whatever the encoder's precision is (gigaam.model.GigaAM.prepare_wav).
    encoded, lengths = model.forward(wav_pad.to(device=device, dtype=torch.float32), wav_lens.to(device))
    return [text for text, _words in model._decode_head(model.heads[HEAD], model.decodings[HEAD], encoded, lengths)]


def transcribe_chunks(model, chunks, batch_size=16, progress=None):
    """Run the model over waveform chunks and return their texts in the chunks' order."""
    global gpu_failed
    import torch
    from core import usage
    results = [None] * len(chunks)
    done = 0
    with torch.inference_mode():
        for batch in batches_by_length(chunks, batch_size):
            pieces = [chunks[i] for i in batch]
            try:
                texts = _run_batch(model, pieces)
            except (RuntimeError, NotImplementedError):
                if getattr(model._device, "type", "") != "mps":
                    raise
                log.exception("Speech recognition failed on the Apple GPU; going on with the CPU")
                gpu_failed = True
                model.to("cpu")
                release_device_memory("mps")
                texts = _run_batch(model, pieces)
            for i, text in zip(batch, texts):
                results[i] = text
            release_device_memory(model._device)
            done += len(batch)
            if progress:
                progress(done, len(chunks))
    usage.record("asr", seconds=usage.audio_seconds(chunks))   # every pass: files, channels, live windows, whispers
    return results


def split_long(samples):
    """[(start in seconds, piece)] of one waveform (floats, 16 kHz), cut at pauses into what the model takes at once."""
    from core.live import split_at_pauses
    from core.recorder import SAMPLE_RATE
    levels = (samples.clamp(-1, 1) * 32767).short().numpy()
    return [(at / SAMPLE_RATE, samples[at:at + len(piece)]) for at, piece in split_at_pauses(levels)]


def transcribe_file(model, path, vad_path, progress=None):
    """A recording of any length → [{start, end, text}], without the pieces where nothing was said."""
    import torch
    from gigaam.preprocess import SAMPLE_RATE
    from gigaam.vad_utils import segment_audio_file
    # The detector is tiny: on the CPU it takes about a second per ten minutes and never competes for the GPU.
    chunks, bounds = segment_audio_file(path, SAMPLE_RATE, device=torch.device("cpu"), vad_model_path=vad_path)
    texts = transcribe_chunks(model, chunks, progress=progress) if chunks else []
    return [{"start": round(start, 3), "end": round(end, 3), "text": text.strip()}
            for (start, end), text in zip(bounds, texts) if text and text.strip()]
