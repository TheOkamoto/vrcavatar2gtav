# GTA V Enhanced

Replaces peds of GTA V Enhanced with avatars already built for Legacy. Reading the Legacy install (`D:\GTAV`) is a stopgap source for the
built avatar: the Enhanced mod is meant to be independent of Legacy, which stays a reference for debugging. Nothing here changes how Legacy builds; the Legacy tree
is untouched and the Enhanced install is only read.

    enhanced\replace_avatar.bat ig_davenorton player_zero player_one player_two

* `replace_avatar.py` compares the Legacy mod against the vanilla Legacy archives, converts what changed and writes
  `<Enhanced>\mods\x64e.rpf` (story NPCs) and `x64v.rpf` (protagonists). The Enhanced game needs the OpenRPF ASI.
* `gen9_worker.py` runs under Blender's Python (szio and pymateria) and holds the conversion fixes. Each one was found by
  comparing our output with Rockstar's own Enhanced files and checked in game; the module docstring lists them.
* `replace_avatar.bat` keeps the Python process on the console, so the Legacy CLI's apt-style progress bar
  (`terminal_progress.py`) works. `--dry-run` only lists what would change.

Not yet in Enhanced: the VToon shader, PhysBones and everything the ASIs do (hidden accessories show, no cloth or physics).
