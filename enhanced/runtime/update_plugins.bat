@echo off
rem Copies the plugins compiled by vtoon\build_trace.bat and asi\build_physbones.bat (staging\enhanced_vtoon) into this folder, which is where
rem the builder takes them from, and writes plugins.json (their hashes and the data format they read).
rem The build scripts stamp each plugin with the git tree of its sources and what was not committed in them: this refuses a plugin whose
rem stamp is missing, belongs to another file, names other sources than the ones checked out now, or was built with uncommitted changes
rem (a diagnostic probe, say). Order: commit the sources, build both plugins, run this, commit the plugins.
python -X utf8 "%~dp0..\plugin_manifest.py" update || exit /b 1
