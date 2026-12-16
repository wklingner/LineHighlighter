# Line Highlighter

My app follows your eyes with a normal webcam and highlights the line you're reading, in any app.

The main idea is that it tracks reading, not just where your eyes are pointing. Webcam eye tracking is pretty noisy - it's usually off by more than the space between two lines - so the app doesn't just jump to whatever line your gaze lands on. Instead it keeps track of where you are in the text, kind of like a person sitting next to you would. You read left to right, jump back to the start of the next line, sometimes pause, sometimes look away, and the highlight follows along.

Everything runs on your own computer. Camera and screen images are never saved or sent anywhere.

## Why I made this

I'm a college student and I don't want to waste money on books, so I read a lot of free ones online. I got the idea for this when I was reading [The Strange Case of Dr Jekyll and Mr Hyde on Project Gutenberg](https://www.gutenberg.org/cache/epub/43/pg43-images.html). The page is basically one big wall of text, and I kept losing my place and having a hard time following it. I wanted something that would just keep track of the line I'm on for me, without having to buy a physical copy or use a special reading app.

## What you need

1. A Mac on macOS 12 Monterey or newer (this is the main target). Windows 10/11 and Linux should also work but are less tested
2. Any webcam, built in or USB - good light on your face from the front matters more than the camera
3. Python 3.12 if you're running it from the code (3.13 won't work yet)
4. Camera and Screen Recording permission (the Mac asks the first time)

## Setting it up from the code

Open Terminal and go into the project folder:

```
cd ~/Desktop/LineHighlighter
```

If your prompt starts with `(base)`, Anaconda is on - turn it off first so it doesn't mix things up:

```
conda deactivate
```

Then make the project's own Python environment and install everything:

```
python3.12 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install --only-binary=:all: -e ".[dev]"
```

The `--only-binary=:all:` part is important. Without it pip sometimes tries to build OpenCV from scratch and fails.

Then start the app:

```
.venv/bin/python -m linehighlighter
```

Other ways to start it:

- `--mouse` follows your mouse instead of your eyes (good for trying it without a camera)
- `--calibrate` opens calibration right away
- `--check-camera` checks the camera and eye tracker step by step and tells you what's wrong

## How to use it

1. Press **Start reading**. The first time it walks you through a short calibration (about 30 seconds) - just look at each dot until it disappears and keep your head still
2. It gives the calibration a grade. If it says Fair or Poor, fix the light on your face and try again
3. Read normally in any app. The highlight finds your line and moves with you
4. Click the big colour circle to change the highlight colour
5. You can close the window and it keeps running from the icon in the menu bar at the top of the screen. That dropdown has start/stop, show/hide, colour, eyes or mouse, calibrate and diagnostics

On the Mac the app runs without a Dock icon on purpose. That's the only way macOS lets the highlight show up over full screen apps. You can turn the Dock icon back on in Settings › General, but then it won't work over full screen apps.

The status tile shows what the app thinks you're doing: reading, next line, paused, looking away, finding your place, following the scroll, or can't see your eyes. When you look away or it loses your face, it keeps your place and waits for you.

## If something isn't working

**The camera won't start**

Run the camera check:

```
.venv/bin/python -m linehighlighter --check-camera
```

Most of the time it's the camera permission. When you start the app from Terminal, the Mac asks for permission for Terminal, not for Line Highlighter. Turn it on in System Preferences › Security & Privacy › Privacy › Camera (System Settings › Privacy & Security › Camera on newer macOS), then fully quit Terminal with ⌘Q and try again.

If you see `Symbol not found: _objc_claimAutoreleasedReturnValue`, the face tracking library is too new for your macOS. Run this and restart:

```
.venv/bin/python -m pip install "mediapipe==0.10.15"
```

**The highlight gets stuck or is on the wrong line**

Turn on Settings › Eye tracker › Show diagnostics. While you read you'll see:

- Red dots - where the eye tracker thinks you're looking
- Grey circles - dots it threw away as glitches
- Blue ring - the smoothed version
- White diamond - what the line reader actually uses
- A panel with which line it picked and how sure it is

How to read it:

1. Dots on the right line but the highlight stays behind - the line reader is being too careful, move Settings › Reading › Line changes toward quick
2. Dots always a line too high or too low - recalibrate
3. Dots jumping all over the place - the tracking is too noisy, get better light, sit still and recalibrate

**The highlight disappears over full screen apps**

Make sure Settings › General › Show in the Dock is off. If it still happens, open the log (Settings › General › Open diagnostics folder) and look for lines starting with `overlay` or `macOS activation policy`.

## How it works

There are basically five parts:

1. **Finding your eyes** - Google's MediaPipe face model (through the EyeTrax project) finds your face and irises in the camera picture
2. **Calibration** - you look at 13 dots so it can learn which eye position matches which spot on the screen. 4 more dots are kept back to test how accurate it really is, which is where the grade comes from
3. **Cleaning up the signal** - one-off glitches get thrown out (a jump only counts if the next frame agrees), and the jitter gets smoothed out
4. **Finding the lines on screen** - it doesn't read the words at all, it just finds the shape of the text. It traces the edges of the letters, groups letters into words, words into lines and lines into paragraphs. If the screen hasn't changed it doesn't redo this, and if you scroll it measures exactly how far
5. **Figuring out which line you're on** - it keeps a percentage for every line ("85% line 7, 10% line 8...") and updates it as you read. A few rules do most of the work:
   - Reading slowly to the right and then jumping quickly back left means you went to the next line, no matter where on the screen it happens
   - If you stop way before the end of the line it thinks you're on, but right where a short line nearby ends (like the last line of a paragraph), it realises it was one line off and fixes itself
   - It starts at the beginning of the paragraph you're looking at, unless you're already clearly reading a line further down
   - Looking away or losing your face never moves your place
   - It slowly corrects for the tracker being a bit too high or low, separately for different parts of the screen

The highlight itself is a see-through window on top of everything. You can click through it, and it's hidden from the app's own screenshots so it doesn't confuse the line finder.

## Things I'd like to improve

1. **The eye tracking itself is hard.** A webcam only sees your eye as about 20-25 pixels wide, and looking from one side of the screen to the other only moves your iris about 4-5 camera pixels. So the raw tracking is usually 1.5-3 cm off on the screen, which is 3-6 normal lines of text. Bad light, glasses glare, moving your head after calibrating and sitting far away all make it worse. That's why the app leans on the reading pattern instead of the exact position, and why bigger text (⌘ +) helps a lot. Using 720p instead of 640×480 might help a bit, which I'd like to try
2. **The line finder doesn't handle em dashes and tables well yet.** Em dashes (really common in Swedish, especially for dialogue) are so thin that the app throws them away as noise, and the gap that's left makes it think one line is two lines. That messes up the highlight and the "next line" logic. Tables get read down each column instead of across each row. The plan is to let dashes and other small marks connect words instead of being thrown away, make "next line" always mean the line below, and recognise tables so each row is treated as one line

Other limits to know about:

- A calibration that's off by more than half a line can't be noticed from the eyes alone, so if the highlight is always one line off, recalibrate
- It works on one screen at a time (each screen has its own calibration)
- On Linux you need a desktop with window transparency, and Wayland might block screen capture
- So far it's been tested in simulation and on Linux, and the Mac version runs on Monterey. The Windows build hasn't been tried on a real machine yet

## For developers

Running the tests and the accuracy benchmark:

```
.venv/bin/python -m pytest
.venv/bin/python tools/benchmark.py 6
```

There are 61 tests (the end-to-end one only runs on Linux with xvfb). The benchmark runs simulated readers with realistic webcam noise and compares the current version with the original prototype.

How the code is organised:

```
src/linehighlighter/
  app.py              starts the app
  controller.py       connects everything, the only thing the windows talk to
  core/               the reading logic, no UI code
    gaze_filter.py      glitch removal and smoothing
    layout.py           finds words, lines, paragraphs and columns
    change.py           checks if the screen changed or scrolled
    reading.py          figures out which line you're on
    simulator.py        fake readers for testing
  tracking/           EyeTrax, mouse mode and calibration
  capture/            screenshots and screen handling
  ui/                 main window, settings, calibration screen, highlight, menu-bar icon
tests/                all the tests
tools/                benchmark and debugging tools
packaging/            scripts to build the installable app
legacy/               the original prototype (only used to compare in the benchmark)
```

To build the installable app, run the script for your system on that system: `./packaging/build_macos.sh` on a Mac (makes the .app and a .dmg), `packaging\build_windows.ps1` on Windows, or `./packaging/build_linux.sh` on Linux.