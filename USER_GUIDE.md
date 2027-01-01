# SongMerge user manual

SongMerge combines a Rocksmith song, Guitar Pro tab or MIDI file with the same song from Clone Hero, Rock Band or Guitar Hero. You get one song for feedBack with the playable parts from both.

## Before you start

- You need the Rocksmith song (a file ending in `.psarc`), or one of the other files listed under "Guitar Pro, MIDI and other files", and the same song for Clone Hero, Rock Band or Guitar Hero.
- Keep everything in the `SongMerge` folder together if you move or share it.

## Merge one song

1. Under **Rocksmith, Guitar Pro or MIDI**, click **Choose songs** and pick one song file.
2. Under **Clone Hero, Rock Band or Guitar Hero**, click **Choose song** and pick the matching song. For Clone Hero, that is the `notes.mid` or `notes.chart` file in the song's folder.
3. **Save finished songs to** shows where the song will go. Click **Change** to use another folder.
4. Click **Merge songs**.

The highway shows how far through the whole job SongMerge is, with the time left beside it. With more than one song, **Stop after this song** finishes the current one and then stops.

Each finished song is one file ending in `.feedpak`. It holds the playable parts from both songs:

- **From Rocksmith:** every guitar and bass part, with its tones.
- **From Clone Hero:** drums, Pro Keys, Pro Guitar, Pro Bass and vocal sheet music, plus the separate instrument tracks when the song has them.

When both have the same guitar or bass part, you get both, and the Rocksmith one is named "Lead (Rocksmith)" or "Bass (Rocksmith)".

You normally hear the Rocksmith recording. If the Clone Hero song has Pro Guitar or Pro Bass, you hear the Clone Hero recording instead.

If a file name ends in `- Check timing`, SongMerge was not sure the two songs line up. Play it in feedBack and listen to the drums.

## Merge many songs

1. Choose the folder with your Rocksmith songs, tabs or MIDI files.
2. Choose your Clone Hero folder.
3. Check where the songs will be saved, then click **Merge songs**.

SongMerge matches songs by artist and title. If one song cannot be made, it carries on with the rest. At the end, it tells you how many songs were skipped and lists each one with the reason.

## Guitar Pro, MIDI and other files

These go on the same side as Rocksmith songs.

- **Guitar Pro** (`.gp3`, `.gp4`, `.gp5`, `.gpx`, `.gp`): every guitar, bass and keys part, with its strings, frets, tuning, bends and slides.
- **MIDI** (`.mid`): every guitar, bass and keys part. MIDI does not say where to play a note, so SongMerge works out the strings and frets. They may not be how the song is really played.
- **Sheet music** (`.musicxml`, `.mxl`): the same as MIDI, unless the sheet music includes guitar tab.
- **feedBack songs** (`.feedpak`): adds the other song's drums and other parts to a song you already have.

Guitar Pro, MIDI and sheet music files have no recording, so they always need a song from the other side. You hear the Clone Hero recording, and SongMerge fits the bars of the tab to it. If a file does not give the artist and title, name it `Artist - Title`.

A tab can be for a different version of the song, or leave parts out. If the bars do not fit well, the file name ends in `- Check timing`.

## Make a song from one side

You can choose songs on one side only and leave the other empty. SongMerge tells you first, then tries to make a feedBack song from what you chose.

- **From Rocksmith only:** you get the guitar and bass parts with their tones, but no drums.
- **From Clone Hero, Rock Band or Guitar Hero only:** you get whichever of drums, Pro Keys, Pro Guitar, Pro Bass and vocals the song has.

If you choose a folder, SongMerge makes every song in it. A big folder can take a long time, but you can click **Stop after this song**.

A song made from one side never replaces one that has parts from the other.

Most Pro Guitar charts do not say how the guitar is tuned. SongMerge works out Drop D from the chords when it is clear, and otherwise uses standard tuning. The finished list tells you when that happened. If a song sounds wrong against the recording, check the tuning first.

## Rock Band and Guitar Hero songs

SongMerge needs a free program called Onyx to open these. It does not come with SongMerge.

1. Download the **command-line** version for Windows from [Onyx's own page](https://github.com/mtolly/onyx/releases).
2. Unzip it, rename the folder to `onyx`, and put it in `Documents\SongMerge`. `onyx.exe` should be directly inside that folder.
3. Put your game files anywhere in your Clone Hero folder, but not inside one song's own folder. Then choose the whole folder as usual, or click **Choose song** to pick just one.

These are the files to look for:

- **Xbox 360:** single files, often with a name ending in `_rb3con` or `_rb2con`.
- **PlayStation 3:** files ending in `.pkg`.
- **Wii:** usually a zip holding two folders, ending `_meta` and `_song`. Unzip it and keep the two folders together.
- **Rock Band 4:** songs already copied off a PlayStation 4 and unpacked. Keep each song's files together: the ones ending `.songdta_ps4`, `.rbmid_ps4`, `.mogg` and `.mogg.dta`. This has not been tried with a real song yet.

Each song takes from half a minute to a few minutes longer than a Clone Hero one. Your own files are not changed.

The sound in some game files is locked, and Onyx may unlock it. The law on that differs between countries, so only use songs you are allowed to use.

## Several versions of the same song

Keep every version in your Clone Hero folder and choose that whole folder. SongMerge compares each one with the Rocksmith recording and uses the best. It looks for a matching recording first, then drums that fit the sound, then the most playable parts.

To use one version in particular, choose that version with **Choose song** and pick one Rocksmith song.

## Options

### Adjust timing by hand

Click **Adjust timing by hand** to show these two boxes.

- **Move drums (ms)** replaces the automatic timing with your own number. Leave it empty for automatic.
- **Fine nudge (ms)** is added on top.

Higher numbers make the Clone Hero notes later compared with the Rocksmith ones, and numbers below zero make them earlier. The numbers apply to every song you merge in one go, but not to songs made from one side. **Move drums** is not used for Guitar Pro, MIDI or sheet music files.

These only help when the timing is out by the same amount all the way through.

### Songs

- **Loudness normalisation** sets every song to the same loudness (-16 LUFS, with peaks no higher than -1 dB). Songs with very sharp peaks may stay a little quieter.
- **Vocal sheet music** adds the sung notes from Clone Hero as sheet music. If Rocksmith has no lyrics for the song, the Clone Hero lyrics come with it.

### Duplicate songs

These decide what happens when a song is already in your save folder. With none ticked, it is skipped. Ticking one unticks the others.

- **Replace duplicates** puts the new one in the old one's place.
- **Keep both versions** saves the new one with a number, such as "Breed (2)", in both its file name and its title.
- **Archive duplicates** moves the old one to an `Archive` folder beside your save folder, then saves the new one. Other songs are not moved.

### Pro Drums (BETA)

These are still being tried out. They only work on Rock Band charts that include the movements of the game's animated drummer.

- **Open hi-hat detection** uses those movements to tell open hi-hats from closed ones. It also puts back hi-hat hits that were charted as another cymbal.
- **Crash correction** finds crashes that were charted as a ride or hi-hat and writes them as crashes. It also tells the left crash from the right.
- **Flams** writes a snare hit with both hands as one flam. It cannot tell a true flam from both sticks landing together.

## Vocals in feedBack

To sing along, open the song in the player and choose **Karaoke Highway** under **Visualization & quality**.

The Vocals part may look blank in feedBack's Song Editor, because the editor has no lane for sheet music. That does not mean the vocals are missing.

## How the timing works

SongMerge compares the two recordings all the way through and moves one set of notes to fit the other. It can correct a steady difference and a slow drift. If the recordings do not match, it uses the lyrics, notes and measures instead.

If one is a re-recording, SongMerge can line the songs up measure by measure. The separate instrument tracks are then left out, because they belong to the other recording. The drum fills may be slightly different too, so listen to these songs.

## Troubleshooting

- **Rock Band or Guitar Hero songs were left out:** SongMerge could not find Onyx. See "Rock Band and Guitar Hero songs" above.
- **A Rock Band file is incomplete:** the download was cut off. Download it again.
- **No matching song was found:** check that the Clone Hero folder has a chart, and that the artist and title in `song.ini` match the Rocksmith song.
- **SongMerge asks you to choose a Rocksmith song:** several of them match. The percentage is only how close the names are.
- **A song says "Skipped":** the reason is under its name. If it is already made, tick a box under **Duplicate songs** to make it again.
- **The drums are early or late all the way through:** click **Adjust timing by hand** and try a small number in **Fine nudge (ms)**.
- **The drums drift further off as the song goes on:** the two recordings are probably different versions. Add another Clone Hero version of the song to your Clone Hero folder and merge it again.
- **Karaoke Highway shows lyrics but no notes to sing:** the song does not have them.
