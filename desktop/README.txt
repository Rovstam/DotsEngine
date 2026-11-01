DotsEngine desktop (Windows, CPU only, Python 3.14)
Install, from the DotsEngine folder:  py -3.14 -m pip install -r desktop\requirements.txt
Run:                                  py -3.14 desktop\main.py  [optional: path to a song]
First scan downloads the htdemucs model once (internet needed). A scan takes about 1.3 x song length.
Cache: %LOCALAPPDATA%\DotsEngine\cache    Log: desktop\dotsengine.log    Settings: %LOCALAPPDATA%\DotsEngine\settings.json
Keys: Space play/pause, 1-4 mute stem, Shift+1-4 solo stem.
