Install:  python -m pip install demucs-onnx psutil   (ffmpeg optional; without it the clip is cut with soundfile)
Run:      python bench\bench_separation.py "C:\path\to\song.mp3"   (takes a while: 4 configs x 3 runs each)
Writes:   bench\clip.wav (30 s, overwritten each run), bench\results_<timestamp>.txt and .csv (new each run)
          bench\out\<config>_<run>_<timestamp>\ holds the separated stems and warm-up output.
Cleanup:  bench\out is never deleted by the script. You can delete that folder yourself when finished.
First run downloads model weights (internet needed once). Each config has one unrecorded warm-up run.
