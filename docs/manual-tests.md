# Manual tests

What the automated tests (`.venv\Scripts\python -m unittest discover tests`) cannot check: the exe on a computer
without Python, the browser, the folder dialog and the real album. Run them before a zip is given to others.

**Prerequisites**
- **Test A:** `dist\PhotoMap.zip`, made with `build.cmd`, copied to a Windows computer without Python and unpacked to any folder.
- **Test B:** this computer, `photomap-browser.cmd` and `photomap-quit.cmd` in the project folder. The album
  (`u:\Shared Pictures\Album`) is already indexed there.
- A small folder of photos for the first start on the other computer. Reading the whole album over the network takes
  about 35 minutes there.

**What's new**
PhotoMap shows all photos of a folder and its subfolders on one map in the browser. The first start reads every photo;
after that the map opens at once and only new or changed photos are read. PhotoMap ends when you click **Quit** on the
page or start **Quit PhotoMap.cmd**, and otherwise by itself about 5 minutes after the page is closed.

**Tests on the computer without Python**
1. **Start:** double-click **PhotoMap.exe**. Expect: Windows may warn that the program is not signed (choose **More info** and then **Run anyway**). Then a dialog *PhotoMap: choose the folder with your photos* appears.
2. **Quit while choosing a folder:** leave that dialog open and double-click **Quit PhotoMap.cmd**. Expect: a message *PhotoMap is waiting for a folder to be chosen. Cancel that window, and PhotoMap ends.* Click **Cancel** in the folder dialog. Expect: *PhotoMap.exe* is gone from Task Manager. Start **PhotoMap.exe** again.
3. **First scan:** choose the small folder. Expect: a browser tab opens, the status shows *Reading photos: x of y*, circles appear while it reads, and at the end it shows *Up to date*.
4. **HEIC:** click a circle that has an iPhone photo and open it. Expect: the preview and the large photo both show.
5. **Second start:** start **PhotoMap.exe** again while the tab is open. Expect: no dialog and no second program, just another tab with the same map.
6. **Quit button:** click **Quit** in the status box. Expect: the buttons turn grey, a dark banner says *PhotoMap has ended. You can close this tab.*, and *PhotoMap.exe* is gone from Task Manager within a few seconds. The other PhotoMap tab shows the red banner *PhotoMap is not running. Start it again.* within 15 s.
7. **End by itself:** start **PhotoMap.exe**, close all PhotoMap tabs and wait 6 minutes. Expect: *PhotoMap.exe* is gone from Task Manager.
8. **Drop a folder:** drag another photo folder onto **PhotoMap.exe**. Expect: the map of that folder opens without a dialog.
9. **Quit PhotoMap.cmd:** with the map open, double-click **Quit PhotoMap.cmd**. Expect: a black window flashes briefly, *PhotoMap.exe* is gone from Task Manager, and the tab shows the red banner within 15 s. Double-click **Quit PhotoMap.cmd** again. Expect: nothing happens and no error appears.

**Tests on the real album (this computer)**

10. **Fast start:** double-click `photomap-browser.cmd`. Expect: the circles are there within about 3 seconds, and the status says *Checking for changes...* and then *Up to date* after about 15 s.
11. **Counts:** read the line above the buttons. Expect (2026-12-22): *20,868 on the map (1,932 approximate) · 55,388 without a location · 2 unreadable*.
12. **Circles:** zoom in on a large circle. Expect: it splits into smaller circles with their numbers. Circles that contain only approximate photos are hollow.
13. **Panel:** click a circle. Expect: the side panel says *N photos here*, *newest first*, grouped by folder with a count each. Approximate photos carry the label *approximate*. Scrolling further loads more previews. Click another circle. Expect: the panel shows its photos. Click that circle again. Expect: the circle is no longer marked and the panel closes.
14. **Large view:** click a preview. Expect: the photo fills the window, and the caption shows the folder, the name and the date taken. The arrow keys and **‹ ›** move between photos, and **Esc** closes it.
15. **Unreadable photo:** in `izdelki\Katja\2018\2018-03-12 uhani Sylvie komplet baker`, find *komplet in uhani m.jpg* if it has a location. Expect: the folder name shows on grey instead of a preview, and the large view says *This photo cannot be shown.*
16. **Map position is kept:** zoom to a place, wait 2 s, close the tab, and start `photomap-browser.cmd` again. Expect: the map opens at the same place and zoom.
17. **Check now:** add a photo with a location to some album folder, then click **Check now**. Expect: *Reading photos: 1 of 1*, then its circle appears. Remove the photo and click **Check now** again. Expect: the circle disappears.
18. **Quit during a check:** add a few photos to an album folder, click **Check now** and then at once **Quit**. Expect: *PhotoMap has ended. You can close this tab.* Start `photomap-browser.cmd` again. Expect: it reads the rest and ends at *Up to date*, with the counts it would have had without the quit. Remove the photos again afterwards.
19. **photomap-quit.cmd:** with the map open, double-click `photomap-quit.cmd`. Expect: the window closes by itself within a few seconds, PhotoMap (python) is gone from Task Manager, and the tab shows the red banner within 15 s.
20. **Change folder:** start `photomap-browser.cmd`, click **Folder...** and choose another folder. Expect: within a few seconds the map, the counts and the tab title show the new folder. Click a circle in the seconds before the new map appears. Expect: the panel never shows photos of the other folder. Click **Folder...** again and choose the album. Expect: the album map at once, at the position it had before.
21. **Quit from the page during Folder...:** click **Folder...**, leave the folder window open, and click **Quit** on the page. Expect: the banner *PhotoMap ends as soon as its folder window is closed. Then you can close this tab.* Choose a folder in the window. Expect: PhotoMap ends at once (gone from Task Manager), without opening that folder. Start `photomap-browser.cmd`. Expect: the map of the folder from before, not the one chosen.
22. **photomap-quit.cmd during Folder...:** click **Folder...**, leave the folder window open, and double-click `photomap-quit.cmd`. Expect: the message *PhotoMap ends as soon as its folder window is closed.* Click **OK**, then **Cancel** in the folder window. Expect: PhotoMap ends at once, and the tab shows the red banner within 15 s.
23. **Sleeping tab:** switch to another tab and leave the PhotoMap tab in the background for more than 10 minutes, or long enough for Edge to put it to sleep. Return to it. Expect: the map still works, with no red banner. Close it. Expect: PhotoMap ends about 5 minutes later.
24. **Network gone:** disconnect from the network or the `u:` drive and click **Check now**. Expect: *The photo folder cannot be reached. Showing the saved map.*, and the circles and the counts stay. Previews of photos not seen before do not load.
25. **Program ended:** with the tab open, end PhotoMap (python) in Task Manager. Expect: a red banner within 15 s, *PhotoMap is not running. Start it again.* Start it again. Expect: the banner disappears.
26. **Folder name with &:** in Explorer, create a folder named `R&B`, put a photo in it, and drag the folder onto `photomap-browser.cmd`. Expect: the map of `R&B` opens.
27. **Photos untouched:** compare the date and size of a few photos in Explorer before and after these tests. Expect: no change.

**Not supported (not a bug)**
- A tab that the browser unloads completely to save memory counts as closed. PhotoMap ends, and the tab shows the red banner when you go back.
- Photos only in OneDrive (not downloaded) are counted as *only online, not read*.
- Placing photos without GPS by hand is not available.

**Report with:** the test number, what you did, what you expected and what you saw, a screenshot of the page, and
`%LOCALAPPDATA%\PhotoMap\photomap.log` if it exists.
