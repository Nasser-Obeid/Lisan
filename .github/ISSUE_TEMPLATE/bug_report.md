---
name: Bug report
about: Something does not work as it should
title: "[Bug] "
labels: bug
assignees: ""
---

**What happened?**
A clear description of the problem. If there was an error message, copy it here.

**What did you expect to happen?**

**Steps to reproduce**
1. Added video ... (length, format: for example a 12-minute MP4 from a phone)
2. Settings: spoken language ..., Translate to ..., engine and model ..., outputs ...
3. Pressed Start, then ...

**Check system output**
Click **Check system** in Lisan (or run `lisan-cli --check`) and paste the result:

```
paste here
```

**Log**
Attach or paste `job.log` from the hidden `.lisan` folder inside the output folder
(`<video name> - subtitles/.lisan/job.log`), or use **Copy log** on the Log tab.
If Lisan closed by itself, also attach `crash.log` from **Tools > Open settings folder**.
Please check the log for anything private (API keys, client names) before posting.

```
paste here
```

**Your computer**
- Operating system: (for example Windows 11, macOS 15 on M3, Ubuntu 24.04)
- Graphics card and VRAM: (for example RTX 3060 12 GB, none)
- Install type: Full / Light
- Lisan version: (Help menu, or the top of CHANGELOG.md)
- How you started Lisan: Desktop shortcut / run.bat / run.command / run.sh / lisan-cli

**Anything else?**
Screenshots, a short sample file that shows the problem, etc.
