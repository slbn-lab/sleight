"""Built-in listening examples. User presets and pins store their own snapshots."""

from dataclasses import replace

from .preset import STEREO, Preset

# Each row changes one control from default, except for optional bass focus.
# The listening cue names the actual slider and uses the same value as recall.
_EFFECTS = {
    "wider image": ("Final width", 145, "Pull the left and right parts farther apart."),
    "narrower image": ("Final width", 60, "Bring the sides toward the middle."),
    "closer center": ("Center", 3, "Listen for the lead and snare coming forward together."),
    "tighter bass": ("Bass focus", 150, "Bring the lows together under the mix."),
    "wider mids": ("Mid width", 140, "Spread the middle register around the bass."),
    "open highs": ("High width", 145, "Follow the space between cymbals."),
    "softer edges": ("High width", 60, "Draw bright details inward."),
    "soft halo": ("Breadth", 65, "Listen for space around a centered sound."),
    "drier room": ("Reflections", -15, "Listen to the gaps after each hit."),
    "more room": ("Reflections", 5, "Listen for the walls answering a short sound."),
}
ARTIST_LINKS = {"universal": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"}
_ARTISTS = {
    "universal": ("Mid width", 116, "Spread the synths. Opens YouTube.", 65),
    "Utada Hikaru": ("High width", 122, "Let the upper layers open around the lead."),
    "Kanye West": ("Breadth", 38, "Spread a sample. Keep the kick centered.", 105),
    "iyowa": ("Mid width", 78, "Draw busy middle layers in, leaving the highs open."),
    "deathbrain": ("High width", 77, "Bring the outermost ticks closer to the break."),
    "Death Insurance": ("Reflections", -9, "Quiet the room around sharp attacks."),
}
_MATRIX = {"Final width": 0, "Center": 1, "Bass focus": 4, "Mid width": 6, "High width": 7}
_UNITS = {"Center": " dB", "Reflections": " dB", "Bass focus": " Hz"}


def _scene(control, value, cue, guard=0):
    base = Preset.listening().unified()
    if control == "Reflections":
        return replace(base, reflection_db=value)
    matrix = list(STEREO)
    matrix[4] = guard
    if control == "Breadth":
        return replace(base, breadth=value/100, matrix=tuple(matrix))
    matrix[_MATRIX[control]] = value if control in _UNITS else value/100
    return replace(base, matrix=tuple(matrix))


def primary_control(name):
    entry = _EFFECTS.get(name) or _ARTISTS.get(name)
    return entry[0].lower() if entry else ""


def listening_cue(name):
    entry = _EFFECTS.get(name) or _ARTISTS.get(name)
    if not entry:
        return ""
    control, value, cue, *guard = entry
    setting = f"{control} {value}{_UNITS.get(control, '%')}"
    if guard:
        setting += f" + bass focus {guard[0]} Hz"
    return f"{setting} · {cue}"


EFFECTS = {k: _scene(*v) for k, v in _EFFECTS.items()}
ARTISTS = {k: _scene(*v) for k, v in _ARTISTS.items()}
