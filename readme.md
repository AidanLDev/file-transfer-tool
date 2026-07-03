# File Transfer Tool

I have a PI4 that's runs a Plex media server. This tool will be used to provide a GUI for transferring files from the host machine to the PI

I usually use SCP for file transfers but a GUI where I can select the media folder/specific media file and a destination folder on the PI would be ideal

## Running the project

1. Set up venv

- `python -m venv .venv`

2. Activate venv

- Windows: `.\.venv\Scripts\Activate.ps1`
- Linux/Mac: `source .venv/bin/activate`

# 3. Install dependencies into it

pip install -r requirements.txt

# 4. Running the programme

- `python main.py`
