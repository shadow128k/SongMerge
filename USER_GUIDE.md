# SongMerge User Guide

SongMerge combines a Rocksmith PSARC and its matching Clone Hero, Rock Band or Guitar Hero song into one FeedPak with every playable part from both.

## Before you start

- Have the Rocksmith `.psarc` file and its matching Clone Hero song folder available.
- A Clone Hero folder normally contains `notes.mid` or `notes.chart`, plus `song.ini`. Its audio files are used when available to help with alignment.
- For one song, choose the exact PSARC and exact Clone Hero folder. For a collection, choose the two library folders.
- Keep the complete onedir `SongMerge` folder together when moving or sharing the app. Run `SongMerge.exe` from inside that folder; the executable needs its bundled `_internal` and `tools` folders.

## Convert one song

1. Under **Rocksmith songs**, click **Choose songs** and pick one song file.
2. Under **Clone Hero, Rock Band, Guitar Hero**, click **Choose folder** and pick the matching song's folder.
3. **Save finished songs to** shows where the song will go. Click **Change** to use another folder.
4. Click **Merge songs**.

While it works, the highway shows how far through the whole job SongMerge is, with the time left beside it. The time is worked out from how long your songs take, so the very first song you ever merge shows no time. **Show details** opens the full log. With more than one song, **Stop after this song** finishes the current one and then stops.

SongMerge writes one final `.feedpak` per processed song to the output folder. It does not leave a separate Rocksmith-only intermediate package there, and it does not add a `+ch` suffix. Every playable part from both songs is included:

- Rocksmith: all guitar and bass parts, with full tone settings and chord details.
- Clone Hero: drums, pro keys, vocal sheet music, pro guitar and bass, and the separate instrument tracks when the song has them.
- When both have the same guitar or bass part you get both; the Rocksmith one is named, for example, "Lead (Rocksmith)".

Five-button guitar, bass and keys are left out. Extra versions of a Rocksmith part are named "Alt. Lead" or "Bonus Lead". The genre and chart makers are passed on when the song files name them.

SongMerge lines the songs up by comparing the two recordings all the way through. If they cannot be matched (a live version or a different edit) it uses the lyrics, notes and measures instead. When it is still unsure, the filename ends in `- Check timing`. Review that song's drum alignment in FeedBack; the suffix flags timing uncertainty, not a percentage compatibility rating. Bass support may be unavailable on a song without causing this warning.

## Convert a batch

1. Choose a Rocksmith folder containing PSARC files.
2. Choose a Clone Hero library folder containing song subfolders.
3. Leave **Merge all matching songs** ticked.
4. Check the save folder and click **Merge songs**.

SongMerge matches songs by artist and title. Songs that fail or cannot be matched are reported, while batch processing continues where possible.

## Songs without Rocksmith

Some Clone Hero and Rock Band 3 songs have Pro Guitar or Pro Bass: real strings and frets. SongMerge can make these into songs on their own.

1. Tick **Songs without Rocksmith**.
2. Choose your Clone Hero, Rock Band or Guitar Hero folder.
3. Choose your Rocksmith folder to make only the songs that are not in it, as well as the normal merges. Or leave the Rocksmith box empty to make every song that has Pro Guitar or Pro Bass.
4. Click **Merge songs**.

- These songs have no Rocksmith tones, and use the Clone Hero recording.
- A song already made with Rocksmith parts is never replaced by one without them.
- If you pick single Rocksmith files instead of a folder, this option does nothing.
- Most of these charts do not say how the guitar is tuned. SongMerge works out Drop D from the chords when it is clear, and otherwise uses standard tuning. The finished list tells you when that happened. If a song sounds wrong against the recording, the tuning is the first thing to check.

## Rock Band and Guitar Hero songs

SongMerge can also use songs made for the Rock Band and Guitar Hero games:

- **Xbox 360:** single song files, often with a name ending in `_rb3con` or `_rb2con`.
- **PlayStation 3:** files ending in `.pkg`.
- **Wii:** these usually come as a zip holding two folders, ending `_meta` and `_song`. Unzip it and keep the two folders together.

1. SongMerge needs a free program called Onyx, which does not come with it. Download the **command-line** version for Windows from [Onyx's own page](https://github.com/mtolly/onyx/releases).
2. Unzip it, rename the folder to `onyx`, and put it in `Documents\SongMerge`. `onyx.exe` should be directly inside that folder.
3. Put your game files anywhere in your Clone Hero folder, but not inside one song's own folder. Then choose the whole folder as usual.

SongMerge only converts the songs that match one of your Rocksmith songs, which can take from half a minute to a few minutes each. The converted copy is temporary, and your own files are not changed. From there the song is treated like any other Clone Hero version. Song packs work too.

The sound in some game files is locked, and Onyx may unlock it. The law on that differs between countries, so only use songs you are allowed to use.

Rock Band 4 songs are taken too, but no real one has been tried yet. They must already be copied off a PlayStation 4 and unpacked. Keep each song's files together: the ones ending `.songdta_ps4`, `.rbmid_ps4`, `.mogg` and `.mogg.dta`.

Tried so far: Rock Band 2 and 3, Guitar Hero III and Guitar Hero: Warriors of Rock. SongMerge also passes other files that Onyx can open, such as copied game discs and songs from the other Guitar Hero games, but those have not been tried.

## Several versions of the same song

If you have more than one Clone Hero version of a song, it is best to keep them all in your Clone Hero folder and choose that whole folder, not one song's folder. SongMerge compares every version with the Rocksmith recording and uses the best one:

1. A version whose recording matches the Rocksmith one all the way through comes first.
2. A version whose drums are plainly off the sound is avoided.
3. Then the one with the most real guitar, bass and keys parts.
4. If they are still about equal, the one with the closest drums, then separate instrument tracks, then more drum notes.

The log lists each version, how well it fits and which one was used. Comparing takes extra time for each version. If you choose one song's own folder, SongMerge uses that version without comparing. If none of the versions match, the best of them is used and the song is marked "Check timing".

The names must be close enough to match. Notes in brackets such as "(Live)" or "(Rock Band 2)" are ignored.

If one Clone Hero song matches several Rocksmith files, SongMerge still asks you which Rocksmith file to use.

## Settings

### Drums

Five-lane and four-lane Pro Drums charts are both handled automatically; there is nothing to choose.

### Adjust timing by hand

Click **Adjust timing by hand** to show these two boxes.

- **Move drums (ms)** overrides automatic alignment. Leave it blank to use automatic alignment.
- **Fine nudge (ms)** is added to the automatic alignment or manual offset.
- Positive values move Clone Hero notes later; negative values move them earlier.
- In batch mode, these values apply to every song in the batch.

A constant offset can correct a song that is uniformly early or late. If the drums gradually drift across the song, the timing map or tempo/meter interpretation is likely the issue; a constant offset will not fix that drift.

### Song and file options

- **Rocksmith audio** is checked by default and includes Rocksmith audio in the package.
- **Even loudness** is checked by default and sets every song to the same loudness (-16 LUFS, -1 dBTP). Uncheck it to keep the source loudness.
- **Merge all matching songs** is checked by default. Every chosen Rocksmith song that has a match is merged, one after another.
- **Songs without Rocksmith** is off by default. See "Songs without Rocksmith" above.
- **Archive older songs first** is off by default. When checked, everything in the output folder, including subfolders, is first moved to an Archive folder beside it.
- **Replace songs already made** is off by default. If an output name already exists, the conversion stops for that song. Check this option to replace it.

### Pro Drums (BETA)

These extras are still being tried out. They only affect songs with a Rock Band chart that includes the animated drummer.

- **Advanced hi-hats** is checked by default. Rock Band charts include the movements of an animated drummer, which show when the hi-hat is open and when a hi-hat hit was charted on another cymbal's color. SongMerge uses them to write open and closed hi-hats. Uncheck it to go by the chart colors alone.
- **Crash correction** is off by default. When checked, the same movements are used to write a crash that was charted as a ride or hi-hat as a crash. It also tells the left crash from the right. SongMerge writes the crash that was really struck; which lane each crash uses is up to the player app. Where both share a lane, the two notes of a double crash sit on top of each other. Charts without an animated drummer are not changed by either option.
- **Flams** is off by default. When the animated drummer strikes the snare with both hands, the chart shows a snare and a high tom together. When checked, SongMerge writes these as one snare hit marked as a flam. The chart cannot tell a true flam from both sticks landing together.

## Vocals in FeedBack

**Vocals** is checked by default. SongMerge prefers pitched vocal events from the Rocksmith package and falls back to pitched notes in a Clone Hero MIDI chart. Clone Hero vocal notes and lyrics are shifted onto the Rocksmith song timeline. When Clone Hero supplies the fallback pitches, SongMerge uses the matching aligned Clone Hero lyrics and writes the `vocal_pitch.json` sidecar used by karaoke visualizations. Uncheck the option to omit a generated Vocals notation arrangement; existing Rocksmith content and lyric text remain in the package. SongMerge packages the vocal data; it does not install FeedBack plugins.

To sing along in FeedBack, open the song in the player and choose **Karaoke Highway** under **Visualization & quality**. The visualization shows lyric syllables and pitch targets during vocal phrases. The Vocals entry may appear blank in FeedBack's Song Editor: that editor does not expose a standard note-editing lane for this notation-only vocal arrangement. A blank editor lane does not mean the FeedPak lacks vocals. If Karaoke Highway shows lyrics but no pitch targets, check that the selected FeedPak includes pitched vocal events and that the vocal visualization is active.

## Alignment notes

Clone Hero timing is moved onto the Rocksmith recording with one straight-line shift: a steady offset plus a slow drift. SongMerge finds that line by comparing the two recordings through the whole song, and falls back to lyrics and Lead/Bass notes when they cannot be matched. If the speed difference itself changes slowly through the song, it uses one gentle curve for the whole song instead. Notes are not snapped to a grid.

If the two recordings are different (a re-recording, or one that plays faster) but the song is laid out the same, SongMerge lines them up measure by measure instead. It only does this when the guitar and bass notes and the drum sound clearly agree all the way through. The separate instrument tracks are then left out, because they belong to the other recording. A re-recording can have slightly different drum fills, so listen to these songs.

Sometimes the notes themselves wander off the recording, on the Rocksmith or the Clone Hero side. When the recording clearly shows which side is wrong, SongMerge moves that side back onto it: measure lines, guitar, bass and tone changes for Rocksmith; drums and other Clone Hero notes for Clone Hero. The log then says "steadied" and gives the times.

Review converted songs in FeedBack, especially songs with tempo or time-signature changes. The audio and guide comparisons are timing aids; they are not a guarantee that every drum note is correct. Manual offset/nudge controls can help with a uniform shift, but they cannot repair section-by-section drift.

## Troubleshooting

- **Rock Band or Guitar Hero files were left out:** SongMerge could not find Onyx. See "Rock Band and Guitar Hero songs" above.
- **A Rock Band file is incomplete:** the download was cut off. Download it again.
- **No matching song found:** check that the Clone Hero folder has a chart file and that `song.ini` artist/title fields match the PSARC.
- **SongMerge asks you to choose a Rocksmith file:** several of them match the Clone Hero song. The percentage shown is only how close the names are.
- **You want a different Clone Hero version from the one SongMerge used:** choose that version's own folder and one Rocksmith file.
- **Output already exists:** tick **Replace songs already made** or select a different output folder.
- **The drums are uniformly early or late:** use a small manual offset or fine nudge and inspect the result.
- **The drums drift more as the song progresses:** this is not a simple offset problem. The two recordings are probably different versions; add another Clone Hero version of the song to your Clone Hero folder and convert it again.
- **The Vocals arrangement is listed but appears blank in Song Editor:** this is expected for the notation-only vocal arrangement; use Karaoke Highway in the player to view lyrics and pitch targets.
- **Karaoke Highway shows lyrics but no pitch targets:** confirm that the selected FeedPak includes pitched vocal events and that Karaoke Highway is the active visualization.

## Current limits

- Five-button guitar, bass and keys are not included.
- Even loudness does not yet change the sound of merged songs that use Clone Hero Pro Guitar or Pro Bass.
- Songs with uncertain timing, such as most live versions and different edits, are only flagged, not fixed.
- The packaged app has been smoke-checked for startup, conversion, sequential matching, and multiple-match selection. Separate UI checks are still needed for overwrite prompts, and manual offset/nudge entry.
