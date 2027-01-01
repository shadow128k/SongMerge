# SongMerge user manual

SongMerge combines a Rocksmith song with the same song from Clone Hero, Rock Band or Guitar Hero. You get one song for feedBack with the playable parts from both.

## Before you start

- You need the Rocksmith song (a file ending in `.psarc`) and the matching Clone Hero song folder.
- A Clone Hero song folder holds `notes.mid` or `notes.chart`, and usually `song.ini` and the song's audio. SongMerge uses the audio to line the two songs up.
- Keep everything in the `SongMerge` folder together if you move or share it. `SongMerge.exe` needs the `_internal` and `tools` folders beside it.

## Merge one song

1. Under **Rocksmith songs**, click **Choose songs** and pick one song file.
2. Under **Clone Hero, Rock Band or Guitar Hero**, click **Choose folder** and pick the matching song's folder.
3. **Save finished songs to** shows where the song will go. Click **Change** to use another folder.
4. Click **Merge songs**.

While it works, the highway shows how far through the whole job SongMerge is, with the time left beside it. The time is worked out from how long your songs take, so the very first song you ever merge shows no time. **Show details** opens the full log. With more than one song, **Stop after this song** finishes the current one and then stops.

Each finished song is one file ending in `.feedpak`. It holds the playable parts from both songs:

- Rocksmith: all guitar and bass parts, with full tone settings and chord details.
- Clone Hero: drums, Pro Keys, vocal sheet music, Pro Guitar and Pro Bass, and the separate instrument tracks when the song has them.
- When both have the same guitar or bass part, you get both. The Rocksmith one is named, for example, "Lead (Rocksmith)".

Five-button guitar, bass and keys are left out. Extra versions of a Rocksmith part are named "Alt. Lead" or "Bonus Lead". The genre and chart makers are passed on when the song files name them.

SongMerge lines the songs up by comparing the two recordings all the way through. If they cannot be matched (a live version or a different edit), it uses the lyrics, notes and measures instead. When it is still unsure, the file name ends in `- Check timing`. Play that song in feedBack and listen to whether the drums line up.

## Merge many songs

1. Choose your Rocksmith folder.
2. Choose your Clone Hero folder.
3. Leave **Merge all matching songs** ticked.
4. Check where the songs will be saved, then click **Merge songs**.

SongMerge matches songs by artist and title. If one song cannot be made, it carries on with the rest. **Show details** lists the songs that were not made and why.

## Songs without Rocksmith

Some Clone Hero and Rock Band 3 songs have Pro Guitar or Pro Bass: real strings and frets. SongMerge can make these into songs on their own.

1. Tick **Songs without Rocksmith**.
2. Choose your Clone Hero, Rock Band or Guitar Hero folder.
3. Choose your Rocksmith folder to make only the songs that are not in it, as well as the normal merges. Or leave the Rocksmith box empty to make every song that has Pro Guitar or Pro Bass.
4. Click **Merge songs**.

- These songs have no Rocksmith tones and use the Clone Hero recording.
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

If one Clone Hero song matches several Rocksmith songs, SongMerge asks you which one to use.

## Options

Five-lane and four-lane drums are both handled automatically, so there is nothing to choose.

### Adjust timing by hand

Click **Adjust timing by hand** to show these two boxes.

- **Move drums (ms)** replaces the automatic timing. Leave it empty to use the automatic timing.
- **Fine nudge (ms)** is added on top of the automatic timing or your own number.
- Higher numbers move the Clone Hero notes later. Lower numbers, below zero, move them earlier.
- When you merge many songs, the numbers apply to all of them.
- Songs without Rocksmith ignore both numbers.

These help when the drums are early or late by the same amount all the way through. They cannot fix drums that drift further off as the song goes on.

### Song

- **Loudness normalisation** is ticked to begin with. It sets every song to the same loudness (-16 LUFS, with peaks no higher than -1 dB). A song with very sharp peaks may stay a little quieter. Untick it to keep the original loudness.
- **Vocal sheet music** is ticked to begin with. It adds the sung notes as sheet music. Lyrics are kept either way.

### Files

- **Merge all matching songs** is ticked to begin with. Every chosen Rocksmith song that has a match is merged, one after another.
- **Songs without Rocksmith** starts off. See "Songs without Rocksmith" above.
- **If a song is already made** decides what happens when the song is already in your save folder:
  - **Skip it** leaves the old one alone and moves on to the next song.
  - **Replace it** puts the new one in its place.
  - **Keep both** saves the new one with a number, such as "Breed (2)", in both its file name and its title.
  - **Archive the old one** moves the old one to an `Archive` folder beside your save folder, then saves the new one. Other songs are not moved.

### Pro Drums (BETA)

These extras are still being tried out. They only affect songs with a Rock Band chart that includes the animated drummer's movements.

- **Open hi-hat detection** is ticked to begin with. The drummer's movements show when the hi-hat is open, and when a hi-hat hit was charted as another cymbal. SongMerge uses them to write open and closed hi-hats. Untick it to go by the chart alone.
- **Crash correction** starts off. It uses the same movements to find crashes that were charted as a ride or hi-hat, and writes them as crashes. It also tells the left crash from the right. Which lane each crash uses is up to the player app. Where both share a lane, the two notes of a double crash sit on top of each other.
- **Flams** starts off. When the drummer hits the snare with both hands, the chart shows a snare and a high tom together. This writes them as one snare hit marked as a flam. The chart cannot tell a true flam from both sticks landing together.

## Vocals in feedBack

SongMerge uses the sung notes from the Rocksmith song when it has them, and the Clone Hero ones when it does not.

To sing along, open the song in the player and choose **Karaoke Highway** under **Visualization & quality**. It shows the lyrics and the notes to sing.

The Vocals part may look blank in feedBack's Song Editor, because the editor has no lane for sheet music. That does not mean the vocals are missing.

## How the timing works

Clone Hero timing is moved onto the Rocksmith recording with one straight-line shift: a steady offset plus a slow drift. SongMerge finds that line by comparing the two recordings through the whole song, and falls back to the lyrics and the lead and bass notes when they cannot be matched. If the speed difference itself changes slowly through the song, it uses one gentle curve for the whole song instead. Notes are not snapped to a grid.

If the two recordings are different (a re-recording, or one that plays faster) but the song is laid out the same, SongMerge lines them up measure by measure instead. It only does this when the guitar and bass notes and the drum sound clearly agree all the way through. The separate instrument tracks are then left out, because they belong to the other recording. A re-recording can have slightly different drum fills, so listen to these songs.

Sometimes the notes themselves wander off the recording, on the Rocksmith or the Clone Hero side. When the recording clearly shows which side is wrong, SongMerge moves that side back onto it: measure lines, guitar, bass and tone changes for Rocksmith; drums and other Clone Hero notes for Clone Hero. The log then says "steadied" and gives the times.

Listen to finished songs in feedBack, especially ones that change speed or time signature. The comparisons are a good guide, but they cannot promise that every drum note is right.

## Troubleshooting

- **Rock Band or Guitar Hero files were left out:** SongMerge could not find Onyx. See "Rock Band and Guitar Hero songs" above.
- **A Rock Band file is incomplete:** the download was cut off. Download it again.
- **No matching song was found:** check that the Clone Hero folder has a chart, and that the artist and title in `song.ini` match the Rocksmith song.
- **SongMerge asks you to choose a Rocksmith song:** several of them match. The percentage is only how close the names are.
- **You want a different Clone Hero version from the one SongMerge used:** choose that version's own folder and one Rocksmith song.
- **A song says "Skipped":** it is already in your save folder. Change **If a song is already made** to make it again.
- **The drums are early or late all the way through:** click **Adjust timing by hand** and try a small number in **Fine nudge (ms)**.
- **The drums drift further off as the song goes on:** the two recordings are probably different versions. Add another Clone Hero version of the song to your Clone Hero folder and merge it again.
- **Karaoke Highway shows lyrics but no notes to sing:** neither song has the sung notes.

## Current limits

- Five-button guitar, bass and keys are not included.
- Songs with uncertain timing, such as most live versions and different edits, are only marked, not fixed.
