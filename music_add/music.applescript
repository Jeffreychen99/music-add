on run argv
set mode to item 1 of argv
set sep to ASCII character 31
set output to ""
tell application "Music"
if mode is "scan" then
set lib to library playlist 1
set ids to persistent ID of every track of lib
set titles to name of every track of lib
set trackArtists to artist of every track of lib
set trackGenres to genre of every track of lib
set trackAddedDates to date added of every track of lib
set scanMoment to current date
repeat with i from 1 to count of ids
set output to output & "T" & sep & (item i of ids) & sep & (item i of titles) & sep & (item i of trackArtists) & sep & (item i of trackGenres) & sep & ((item i of trackAddedDates) - scanMoment) & linefeed
end repeat
repeat with p in every user playlist
try
if smart of p is false and special kind of p is none then
set playlistName to name of p
set output to output & "P" & sep & playlistName & linefeed
set trackIDs to persistent ID of every track of p
repeat with trackID in trackIDs
set output to output & "M" & sep & playlistName & sep & (contents of trackID) & linefeed
end repeat
end if
end try
end repeat
return output
else if mode is "set-genres" then
set changed to 0
repeat with i from 2 to count of argv by 3
set trackID to item i of argv
set oldGenre to item (i + 1) of argv
set newGenre to item (i + 2) of argv
set matches to every track of library playlist 1 whose persistent ID is trackID
if (count of matches) is not 1 then error "Track missing or ambiguous: " & trackID
set t to item 1 of matches
if genre of t is not oldGenre then error "Genre changed since snapshot: " & trackID
set genre of t to newGenre
set changed to changed + 1
end repeat
return changed as text
else if mode is "import" then
set imported to add (POSIX file (item 2 of argv)) to library playlist 1
if class of imported is list then
set t to item 1 of imported
else
set t to imported
end if
-- The MP3 already contains its title, artist and genre.
set importedID to persistent ID of t
if (count of argv) > 2 then
set playlistName to item 3 of argv
try
set libraryTrack to first track of library playlist 1 whose persistent ID is importedID
set dest to first user playlist whose name is playlistName
if (count of argv) > 3 then
if item 4 of argv is "no-shuffle" then set shufflable of libraryTrack to false
end if
duplicate libraryTrack to dest
on error detail
return importedID & linefeed & "Could not finish adding to " & playlistName & ": " & detail
end try
end if
return importedID
end if
end tell
end run
