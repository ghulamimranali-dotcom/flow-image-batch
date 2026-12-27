# Flow Studio · Image Batch and Timeline Editor

A small Windows desktop app for sending a numbered prompt list to Google Flow, saving the generated images as `1.png`, `2.png`, and so on, then building a voiceover slideshow in its timeline editor.

## Build the Windows app

Double-click `build_exe.bat`. It installs the Python packages and builds `dist_flow_autosubmit_fix2\FlowImageBatch\FlowImageBatch.exe`.

## Use it

1. Start `FlowImageBatch.exe`.
2. Choose a `.txt`, `.md`, `.csv`, or `.docx` file and an output folder.
3. Choose a bot Chrome session slot. Each slot has a separate persistent browser folder from everyday Chrome.
4. Click **Start generating**. The app opens a normal, visible Chrome window. Your regular Chrome windows can stay open.
5. In that window, sign in to Google if needed and open your Flow project. Chrome also opens `chrome://inspect/#remote-debugging`; enable Remote Debugging there on the first run. Return to the app and click **Continue in Flow**, then approve Chrome's connection prompt if it appears.
6. Open the timeline editor, choose the output folder and voiceover, and load an edit plan CSV. The plan pairs each numbered image with its spoken sentence.
7. Click **Align to voiceover** to transcribe the audio locally and set image cut points from matched sentence starts. Review the timeline, move clips, and adjust durations as needed.
8. Export the slideshow as MP4. It uses hard cuts and includes the voiceover; open the exported video in CapCut for final touches.

Text files support `Prompt 1: ...`, `2. ...`, and multiline prompt bodies. Unnumbered text files use one prompt per nonempty line. CSV files can have a `prompt` column. The app submits the next prompt 10 seconds after Flow accepts the previous one. It keeps retrying if Flow temporarily disables its send control, then downloads completed images and saves them with their prompt numbers. The edit plan CSV uses `image,sentence` columns, for example `1,"The opening sentence."`; use image numbers matching the generated image names and sentence wording that is spoken in the voiceover. On first alignment, the app downloads the small Whisper transcription model (internet needed); transcription runs locally after that. Review unmatched sentences and adjust cut points in the timeline.

The bot keeps its Chrome session folders under `%LOCALAPPDATA%\FlowImageBatch\ChromeProfiles`. They are separate from everyday Chrome data; Google sign-in is saved there after the first manual sign-in. The app does not ask for or store your Google password. Google may reject sign-in if a browser is already under software automation, so this app waits to connect until after you sign in. Chrome 144 and newer also require Remote Debugging to be enabled in `chrome://inspect/#remote-debugging`; Chrome asks you to approve the connection. Google Flow's interface can change, so a change to its prompt or download controls may require an update.

