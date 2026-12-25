# Reference data: the methods to get the MLM2PRO data without typing

## 1. About this document

This document compares the methods to get the shot data of the Rapsodo MLM2PRO into FlopShot without typing. The capture app keeps this data as reference data in the file `reference.json` of a shot record. The document also gives a check list for the owner (section 9).
Issue #141 is the record of this document. The decision stays open in that issue: the owner decides.

**Public sources only.** The research is of 25 December 2026. A program (an agent) read the public pages of section 11. Nobody of this project had the device, the Rapsodo app or an account for this research. Nobody of this project tried a method. No connector was installed or run.

How to read the facts:

- A mark such as [S1] is the source. Section 11 gives the link, the publisher (Rapsodo or another person) and how the page was read.
- Text in quotation marks is a copy of the text of the page.
- "Not found" tells that the sources did not give the fact. Section 10 lists the open questions that are important for the decision, each with its step of the check list.
- Some facts that were not found have no step, because they do not change the decision. They are the last activity of [S19], the delay of a connector, the licences of [S15] and [S24], and the swings that the firmware corrects.
- A sentence with "estimate" or "recommendation" is an opinion of this document, not a fact of a source.

Terms in this document:

| Term | Meaning |
| --- | --- |
| Legacy app | The app "MLM2PRO" of Rapsodo for a phone or a tablet |
| New app | The app "Rapsodo Golf" for a phone or a tablet (version 2.0 of 15 October 2026 [S7]) |
| PC app | The app "Rapsodo Golf for PC" |
| R-Cloud | The web page of Rapsodo with the session history of an account |
| Membership | The paid plan of Rapsodo. The name now is "Core" or "Studios". Older pages tell "Premium". |
| Connector | A program of another person that gets the shots of the MLM2PRO for a simulator program |
| RPT ball | A golf ball with the marks of Rapsodo for the spin measurement |

## 2. Status

**Status: draft.** The research from public sources is complete. The check list of section 9 is not done. The decision is not made.

The short result:

1. **The export from R-Cloud is the best candidate, but it is not sure that it exists for the account of the owner.** Rapsodo contradicts itself (section 4.1). A public program of November 2026 reads such an export. Its column list has 14 of the 15 fields of `reference.json`, but no time for each shot.
2. **Bluetooth and screen reading exist only as programs of other persons.** The terms of Rapsodo have sentences that can apply to the two methods (section 7).
3. **Firmware 6.0.6 of 21 December 2026 changes the situation.** It cannot be undone (section 3.3). No public report about a connector with this firmware was found. This document gives no recommendation about the installation: the owner decides (step 17).
4. Until the check list is done, typing after each shot is the only method that is known to be possible.

## 3. The conditions

### 3.1 What a method must give

The format of `reference.json` is in [the shot record format](shot-record-format.md), section 5.10 (issue #138, pull request #412; not in the main branch on 25 December 2026). A method must give:

- **The values**, as the device shows them, with the unit and with the sign or the letter L or R. The format has 15 fields: `ball_speed`, `club_speed`, `launch_angle`, `launch_direction`, `spin_rate`, `spin_axis`, `carry`, `total`, `side_carry`, `apex`, `descent_angle`, `smash_factor`, `club_path`, `attack_angle` and `shot_type`.
- **The match.** Each shot must go to the correct shot record. Issue #142 matches by the time first and by the sequence of the shots second.
- **The shots without a reading.** The two devices do not miss the same shots. If the method does not show a missed shot, all the later shots of a match by sequence are wrong by one.
- **The source.** `"manual"` for typing, `"import"` for a file, `"live"` for data during the session.

The FAQ of Rapsodo marks 8 values as "(measured)": the ball speed, the club speed, the launch angle, the launch direction, the spin rate, the spin axis, the club path and the angle of attack [S1]. The other 7 values have no mark. This document calls them "calculated", as section 5.10.3 of the format does.

The FAQ has two lists that do not agree. The part about the MLM2PRO tells "15 metrics", with "Shot Type". The part about the MLM2XPRO tells "The MLM2PRO and the MLM2XPRO provide the same metrics", and its list has 14 names, without "Shot Type" [S1]. The table of the plans has "Shot Type" [S3]. This is important for the field `shot_type`: step 7 examines it.

### 3.2 Membership, balls and network

These conditions apply to more than one method. The facts are from Rapsodo, if the text does not tell a different source.

| Subject | Fact |
| --- | --- |
| Without a membership | The new app shows 11 of the 15 values. "Spin Rate, Spin Axis, Attack Angle and Club Path also need a membership." [S1] [S3] |
| Price | Core costs $199.99 for 12 months, Studios $399.99 [S3]. "Memberships are billed yearly; there's no monthly payment option." [S1] |
| Free trial | "The free trial is 21 days." "The trial starts when you choose a plan and complete checkout on the web, not when you first use the device. It can't be paused." It renews automatically if the user does not cancel [S1]. The page of the legacy app in the App Store tells 45 days [S8]. |
| R-Cloud | The table of the plans marks "R-Cloud Access" for all plans, also for the free plan. The number of saved shots is 100 in the free plan and 10,000 in the paid plans [S3]. **Four pages of other persons tell the opposite:** "R-Cloud can only be accessed with an active MLM or MLM2PRO Membership." [S10] A paid membership "is required for R-Cloud access" [S13]. "active membership required" [S14]. "R-Cloud needs an active membership" [S16]. The page [S10] is of 2023, before the new app. Which is correct was not found (step 5). |
| Partner programs | "A Core membership is required for third-party connections." [S1] |
| Spin | "A Titleist or Callaway® RPT™ Golf Ball is required to show spin numbers." In the part about the MLM2XPRO, a different model, the FAQ also tells: "Spin is measured only with an RPT ball selected and the Net environment." If this is the same for the MLM2PRO was not found (step 7). [S1] |
| Shot without a reading | In the general part of the FAQ: "If you see "Invalid Shot", the device couldn't measure that swing." [S1] Firmware 6.0.6: "Failed shots show in the app right away" [S4]. PC app 1.18: "When the device marks spin as not valid, the app shows "-" instead of a misleading number." [S4] What the new app shows for the MLM2PRO is not confirmed (step 7). |
| End of the membership | The user can lose the access to the data in R-Cloud [S6] [S14]. See section 7.3 and step 19. |
| Network | "Sessions and shots are saved on your phone and upload the next time a sync runs while you're online." [S1] |

### 3.3 The firmware of 21 December 2026

The page of the updates of Rapsodo [S4] gives firmware 6.0.6 for the MLM2PRO, with the date 12/21/2026. Four facts are important:

- **The update cannot be undone.** "After updating, the MLM2PRO works with the Rapsodo Golf App and the Rapsodo PC App. It no longer connects to the MLM2PRO App, and the update can't be reversed." The same page tells in a note: "Firmware 6.0.9 and later versions don't work with the legacy MLM2PRO App." The page gives the two numbers 6.0.6 and 6.0.9. Which one is correct was not found (steps 2 and 3).
- **The connection changed.** "Session Encryption - The connection between the app and the device uses a new encryption key every session." If this applies also to the Bluetooth connection of a connector was not found. The connectors of section 5 are older than this firmware.
- **Partner programs.** The page has two texts that do not agree. The note tells: "After updating, your MLM2PRO connects only to the Rapsodo Golf App and Rapsodo PC App. Updates can't be undone." The list of the same firmware has a correction for partner programs: "Shots keep coming through after the first one when a golfer switches from the Rapsodo app to a third-party app." If the partner programs operate with this firmware was not found (steps 2 and 18).
- **The values can change.** The list tells "Ball speed no longer reads low on some full swings." The new app 2.2.1 of the same day tells "Ball physics have been updated." Thus the two versions are important for each session with reference data. The file has a field for each of them (`device`).

Rapsodo gives this advice for an update: "It is recommended to sync your data to the cloud before updating just in case." [S1] What the owner can lose by the update and by a wait is in section 9, part 5.

The legacy app 2.26.0 has the mark "(FINAL VERSION)" on the same page.

## 4. Method A: export from Rapsodo

### 4.1 Does an export exist?

The sources do not agree.

| Source | Date | Text or content |
| --- | --- | --- |
| Rapsodo, FAQ, part about the new app [S1] | Read on 25 December 2026 | "There's currently no option to export session data in CSV or a similar format." |
| Rapsodo, FAQ, part about the MLM2PRO [S1] | Read on 25 December 2026 | "Currently, we don’t offer the ability to export data from a session in CSV or similar format." |
| Rapsodo, product page of the MLM2PRO [S2] | Read on 25 December 2026 | "R-Cloud – Full access to complete session history, shot videos, plus data export" |
| Press text of Rapsodo, copy on another page [S9] | December 2023 | "Users are able to customize their data as well as export it." |
| Another person, golf news [S10] | 15 November 2023 | The list for MLM2PRO members in R-Cloud has "Export session data into a CSV spreadsheet" |
| Another person, a comment with a file [S11] | 5 September 2024 | The file name is `mlm2pro_shotexport_090324.csv`. The comment shows the columns and 8 shots. |
| Another person, a review [S12] | Updated 29 October 2024 | "I just exported a CSV of a range session" "through the online dashboard" |
| Another person, a guide [S13] | 2026 | "as of early 2026 many users report the functionality is inconsistent" |
| Another person, a guide [S14] | 3 August 2026 | "we found no recent forum or Reddit report of anyone actually exporting a CSV from R-Cloud" |
| Another person, a program that reads the export [S15] | November 2026 | "Imports Rapsodo MLM2PRO session CSVs exported from R-Cloud". The example of a file name is `session-range-2026-10-12.csv`. |
| Another person, a program for range sessions [S24] | Read on 25 December 2026 | The program imports "Rapsodo CSV exports" and matches the columns by name. Its examples are "Carry Distance, Flat carry, Side Total (preferred over Side Carry), Descent Angle, Club Speed, Spin Rate". "Average and Std. Dev. rows are skipped." |

**What this shows.** The answers of the FAQ are possibly only about the app, and the product page is about R-Cloud. This is an assumption. The program [S15] is the newest sign that the export exists. Its README tells of tests with "real exports", and it knows a column of the club data that no other source gives. The program [S24] is one more sign. Its README does not tell which of the names come from a real file of Rapsodo. The two programs are not a proof for the account of the owner. The check list examines this (steps 5 and 9 to 12).

The page of the plans tells of a function "Session Detail" with the mark "Coming Soon" [S3]. What it is was not found (step 3).

### 4.2 The data

| Subject | Fact |
| --- | --- |
| File of 2024 [S11] | First a line with the device, the name of the user, and one date with one time. Then the column names: Club Type, Club Brand, Club Model, Carry Distance, Total Distance, Ball Speed, Launch Angle, Launch Direction, Apex, Side Carry, Club Speed, Smash Factor, Descent Angle. The code also expects a line that starts with "average" after the shots. |
| File of 2026, as the program [S15] reads it | The column names are the first line. They are the 13 names of 2024 and also: Attack Angle, Club Path, Club Data Est Type, Spin Rate, Spin Axis, Shot #. The file possibly has more columns that the program does not read. |
| Structure | The two files are different. Thus the format changed, or there is more than one format. |
| Units | "Rapsodo exports have no unit labels." [S15] The program has a setting for metres. |
| Signs | The side carry of the file of 2024 has negative numbers. The code tells: "Positive values indicate a shot to the right, negative to the left" [S11]. The signs of the other columns were not found. |
| Digits | In the file of 2024, the values have one digit after the decimal point and the smash factor has two [S11]. |
| Zeros | One shot of the file of 2024 has the smash factor 0.00, with a ball speed and a club speed in the same line [S11]. Thus a zero is not always a value. |
| Shot type | Not in the two column lists |
| Club Data Est Type | The meaning was not found. |

### 4.3 The comparison data of the method

- **Per shot and live:** one line for each shot, only after the session. The data must first go to R-Cloud (section 3.2).
- **Needs:** an account, R-Cloud in a browser, a network, and a membership for the four values of section 3.2. The sources do not agree if R-Cloud itself needs a membership (section 3.2). If the free plan has the export was not found. No program on a PC other than the browser.
- **Match:** no source gives a column with a time for each shot. The date is in the first line (2024) or in the file name (2026). A shot number exists in 2026. Thus the match is by the sequence of the shots, for each session. A shot that the MLM2PRO did not read is a problem: the PC app 1.18 tells "Failed reads with 0 spin or 0 speed are no longer saved as shots." [S4] Section 8.2 gives a proposal for the match.
- **Reliability:** the reports are different (section 4.1). The README of [S15] also tells that "Rapsodo saves every export from a day under the same file name". Thus give each file a new name immediately.
- **Cost:** money: no more than the membership. Work (estimate): small to medium. The import is issue #142. The work to keep it: Rapsodo can change the columns. A test of the column names shows this immediately.
- **Terms and licence:** a function that Rapsodo gives in R-Cloud is made available by Rapsodo. No sentence of the terms against its use was found. A script that signs in and gets the files automatically is a different thing. The sentences about the data and its publication stay important (section 7.3). FlopShot needs no code of another person for this method.
- **Not known:** if the account has the export, and with which plan. The current columns, units, signs and digits. If there is a time for each shot. How the file shows a missed shot or a deleted shot.

## 5. Method B: Bluetooth

### 5.1 The two types

1. **Partner programs.** Rapsodo gives a connection to "GSPro, E6 CONNECT, Awesome Golf and The Stack System" [S1]. The product page of the MLM2PRO names "GSPRO, E6 and Awesome Golf" [S2]. OpenGolfSim is not in this list. Section 6.2 examines the export of these programs as a separate method.
2. **Connectors of other persons.** They connect a PC directly to the MLM2PRO.

A public interface of Rapsodo for other programs (an API, an SDK or a description of the protocol) was not found. The guide [S16] also tells: "We found no official open API from Rapsodo."

### 5.2 The public connectors

All the facts are from other persons, not from Rapsodo.

| Project | What the project tells about the method | Licence | Last known activity |
| --- | --- | --- | --- |
| [springbok/MLM2PRO-GSPro-Connector](https://github.com/springbok/MLM2PRO-GSPro-Connector) [S17] | Two methods in one program: screen reading, and Bluetooth (the source has a Bluetooth part for the MLM2PRO). The issues of the project are about the two. | GPL-3.0 | Issues of 2026 |
| [OpenGolfSim/MLM2PRO-OGS-Connector](https://github.com/OpenGolfSim/MLM2PRO-OGS-Connector) [S18] | A copy (fork) of the springbok project by the OpenGolfSim project. The README is the same file as the README of springbok and does not tell about OpenGolfSim. The source has the same two methods. | GPL-3.0 | One own change, 8 October 2025 |
| [Duwaynef/MLM2PRO-BT-APP](https://github.com/Duwaynef/MLM2PRO-BT-APP) [S19] | "via direct bluetooth connection". "This is in beta to say the least.. there will be bugs and crashes." | MIT (the licence file has no name and no year) | Not found |
| [adamkoehler1990/mlm2pro-gspro-connector](https://github.com/adamkoehler1990/mlm2pro-gspro-connector) [S20] | "talks to the MLM2PRO over Bluetooth, decodes shots" | GPL-3.0 | 17 November 2026 |

The help of OpenGolfSim [S21] has pages for the launch monitors OpenLaunch Nova, Garmin Approach R10 and GolfTrak. The MLM2PRO is not in its menu.

**How the projects know the protocol.** The credits of [S20] tell: "This tool stands on the reverse-engineering work of the MLM2PRO community." They also tell that the program uses values that are "Rapsodo's own values" to get the access of a session. The README tells that the shot data is encrypted. The project [S19] tells that the user must give a "web api secret". This document does not describe how the projects get the access or how they decrypt the data. Section 5.3 gives only which values the programs read, and their scale. Section 7 gives the terms.

### 5.3 The comparison data of the method

- **Data:** the code of [S18] and of [S20] reads six values for each shot from the device: the club speed, the ball speed, the launch direction, the launch angle, the spin axis and the spin rate. All six are values with the mark "(measured)" of Rapsodo. The carry and the total are not read: a comment in the code of [S18] only guesses two unknown values. The club path, the angle of attack, the apex, the side carry and the descent angle are not there.
- **Digits:** the code reads the angles in steps of 0.1 degrees and the spin rate in steps of 1 rpm. The speed is a number in steps of 0.1 that the code multiplies with 2.2375 to get mph. Thus a step of the speed is approximately 0.22 mph, if the code is correct. The screen of the app is possibly different.
- **Per shot and live:** yes, a short time after the shot. The delay was not found.
- **Needs:** a PC with Bluetooth, a membership, and an authorisation in the Rapsodo app that must be repeated: "every 24 hours" [S20] [S22]. While the PC has the connection, the Rapsodo app is closed: "Once it authenticates successfully close the MLM2Pro application." [S5]
- **Match:** the PC knows the time when the data comes. This is the best match of all the methods without typing.
- **A missed shot:** the maintainer of [S17] gave an answer about this in issue 232 (summary of the page). Data with only zeros is a missed shot of the MLM2PRO. Thus the method can show a "no reading".
- **Reliability:** public reports of problems exist. Three examples of [S17] (summary of the pages):
  - Issue 252: the program does not connect to the MLM2PRO on a new PC.
  - Discussion 116: one connection closed after a short time. After that, the program did not connect again.
  - Issue 267: mostly about the connection to GSPro and crashes of the program. One later comment tells of a new connection to the MLM2PRO after nearly every shot.
  - The README of [S19] also tells "Getting a connection can sometimes be unstable".
- **Cost:** money: the membership. Work (estimate): large to build, and Rapsodo can stop it with an update at each time. The update of 21 December 2026 has "Session Encryption" (section 3.3).
- **Terms and licence:** section 7. The licences permit the use of the code in FlopShot. The terms of Rapsodo have sentences that can apply to this method.
- **Not known:** if a connector operates with firmware 6.0.6, and if Rapsodo agrees to such a use.

## 6. Method C: screen reading, and method D: a partner program

### 6.1 Method C: screen reading (OCR) of the Rapsodo app

The method: the screen of the phone or tablet is shown in a window of the PC, and a program reads the numbers from the picture. A photo of the screen is a second form.

| Project or service (other persons) | What it tells |
| --- | --- |
| [rowengb/GSPro-MLM2PRO-OCR-Connector](https://github.com/rowengb/GSPro-MLM2PRO-OCR-Connector) [S23], MIT, 2023 | Reads six values (ball speed, spin rate, spin axis, launch direction, launch angle, club speed) from the page "Rapsodo Range" of the legacy app. It needs a program that mirrors the screen. The user marks the position of each number. |
| springbok and OpenGolfSim [S17] [S18], GPL-3.0 | The same six values for the MLM2PRO, with the same method |
| matthewhong29/KH-golf-shot-tracker [S24], no licence file found | Reads up to eight values from an iPad with the Rapsodo app: carry, total, side, ball speed, launch angle, launch direction, height, descent angle. The test used "pretend Rapsodo screens": "it read 994 of 996 boxes right". "A real screen can differ". |
| Services with a photo [S13] [S25] | "Screenshot upload to SimSights is the most reliable method to get Rapsodo data imported." This is the text of the seller. The user uploads the picture to the service [S13]. |

The comparison data of the method:

- **Data:** each value that the screen shows at the same time. How many values the new app shows at the same time in the practice mode was not found. The new app has "Analytics metrics can now be reordered via drag and drop." [S4]
- **Digits:** as on the screen. The author of [S24] tells of "one decimal on Rapsodo and a side that comes with an L or R". This is a sign that the app shows letters for the side. It is not confirmed.
- **Per shot and live:** yes, when the numbers on the screen change.
- **Needs:** the phone or the tablet with the Rapsodo app, a mirror program on the PC, and a stable position of the window. The PC app would show the numbers on a PC without a mirror program (estimate). It needs a Core membership [S1].
- **Match:** the PC knows the time when the numbers change. Two equal shots one after the other, or a shot without a reading, are possibly not seen.
- **Reliability:** the user must set the position of each number again when the page of the app changes. The new app had three versions with changes from October to December 2026 [S4]. A wrong number that looks possible can go into the data without a warning. For reference data this is worse than a missing value. Some programs examine this: in [S24], "a decimal point it missed goes back where the dot is", and "a side read without its letter isn't trusted".
- **Cost:** money: none or the membership. Work (estimate): medium to build, and high to keep.
- **Terms and licence:** section 7. The terms name "screen scraping" and "mirror".
- **Not known:** the pages of the new app and of the PC app, and the errors with a real screen.

### 6.2 Method D: a partner program that exports its shots

The partner program gets the shots through the connection that Rapsodo permits. Then the user exports the shots from the partner program. FlopShot imports the file.

| Program | Export | Source |
| --- | --- | --- |
| GSPro (Windows) | "Click “Export CSV” to create a data spreadsheet" in the practice range. The list of changes of GSPro also names the "practice session CSV export". | [S26], another person; [S27], GSPro |
| Awesome Golf | "Select the Export CSV button in the top-right corner of the page". The file has "a column for each data parameter". | [S28], Awesome Golf |
| E6 CONNECT | The program [S15] reads files with the name `shot_data_export_...`. Its test has these columns: course, hole, shot, club type, head speed, total distance, carry distance, apex height, ball speed, back spin, side spin, launch dir, launch angle. The units are in the column names. | [S15], another person. A page of E6 about the export was not found (step 3). |

The comparison data of the method:

- **Data:** the ball data. Rapsodo answers the question "Does club data pass through to GSPro?" with "No." [S1] The source of the distances (carry, total and others) was not found: Rapsodo or the partner program (step 16). A distance of the partner program is not reference data of the MLM2PRO.
- **The head speed of E6 CONNECT** is possibly not a value of the MLM2PRO. If Rapsodo sends club data to E6 was not found (step 16). The code of [S15] tells: "E6's head speed looks rounded or estimated (exact repeats), so treat it as rougher than Rapsodo's."
- **Per shot and live:** the data goes live to the partner program, but the file comes after the session.
- **Needs:** a membership, the program of the partner, the authorisation each 24 hours, a PC with Bluetooth or a tablet. The Rapsodo app is closed during the session (section 5.3). Thus the user cannot see the other values. If these shots go to R-Cloud was not found (step 15).
- **Match:** a time for each shot was not found for a program. The sequence is there. The E6 file has the time of the export in its name [S15].
- **Reliability:** a guide [S14] calls the GSPro export "currently the dependable route". A guide of another person also tells that the authorisation is "by far the most common fix" for a lost connection [S29].
- **Cost:** money: the membership and the partner program. GSPro is "$250 per year" on a page of Rapsodo [S5]. The prices of E6 CONNECT and Awesome Golf were not examined. Work (estimate): as method A.
- **Terms and licence:** the connection is a function of Rapsodo. The terms of the partner programs were not examined.
- **Not known:** the columns of GSPro and Awesome Golf for an MLM2PRO, a time for each shot, and the source of the distances.

## 7. Terms of use and licences

**This section is a reading of public text by a program. It is not legal advice. The owner decides.** The text is from the page "RAPSODO Product TERMS AND CONDITIONS OF USE" [S6], read on 25 December 2026. The page gives no date of its last change. The user manual also names an "End User License Agreement" [S30]. Its text was not found (step 3).

### 7.1 The words "Apps" and "System"

The first paragraph of the terms describes the hardware as sports monitors that measure data of the ball flight. The data "are measured, presented and made accessible via Rapsodo’s applications (the “Apps” and, together with the Hardware and all services made available to you through them or your particular Subscription or Membership, collectively the “System”)".

Thus the "System" is the hardware, the apps and the services together. The values of the MLM2PRO come to the user through the "Apps".

### 7.2 What a user agrees not to do (section 6 of the terms)

| Sentence of the terms | Method that it can touch |
| --- | --- |
| "Use data mining, robots, screen scraping or similar data gathering and extraction tools on the System;" | C. Also A and the table of R-Cloud, if a program and not a person gets the data. |
| "Use, display, mirror or frame the App(s) display;" | C (the mirror of the screen) |
| "Attempt to decipher, decompile, disassemble or reverse engineer any of the software used to provide the System;" | B |
| "Avoid, bypass, remove, deactivate, impair, descramble or otherwise circumvent any technological measure implemented by Rapsodo" (the sentence continues) | B |
| "Attempt to probe, scan, or test the vulnerability of any Rapsodo system or network or breach any security or authentication measures;" | B |
| "Access, tamper with, or use non-public areas of the App(s), Rapsodo’s computer systems, or the technical delivery systems of Rapsodo’s providers;" | B, where the connector uses a web interface of Rapsodo |
| "Obtain or attempt to obtain any materials or information through any means not intentionally made available through the System;" | B and C. Not A and D, if Rapsodo gives the function. |
| "Conduct or attempt to conduct any benchmarking or other performance testing of the App(s);" | Possibly all, also typing. See section 7.3. |
| "Encourage or enable any other individual to do any of the foregoing." | Each method that one of the sentences above touches, if FlopShot publishes it. FlopShot is a public open-source project: other persons can use its code for B or C. |

### 7.3 Other sentences that are important

**Benchmarking.** The sentence names the "App(s)" and not the "System". One reading is that it is about the apps and not about the hardware. This is a reading, not a fact. The text is not clear, because the values come through the apps (section 7.1). The milestone compares these values with the values of FlopShot. If this is "benchmarking" of the apps is a question for the owner and for Rapsodo (step 2). It does not depend on the method.

**The data of the device (section 9, "Rapsodo Content").**

- The terms use this name for "the data and content generated by, or contained within, the System".
- The user agrees that it "contains proprietary and confidential information that is protected by applicable intellectual property and other laws".
- The right to use it is for the time "during your Membership period" and "solely for your personal, non-commercial use".
- These sentences are the nearest to a published data set or report with MLM2PRO values. If the values of the own shots are "Rapsodo Content", "User Content" or both is not clear in the text.
- They do not name a method. Thus they can also touch typed values.
- What applies to a user of the free plan, without a "Membership period", is not clear in the text.

**The content of the user (section 9, "User Content").** Use of the System "may create content (the “User Content”)". The complete sentence about the owner of this content is: "You retain sole responsibility for all User Content, and you represent and warrant that you are the sole or complete owner of all User Content, including any data, information or content therein, or otherwise have the right to grant the rights and licenses set forth herein." Thus the sentence is a declaration of the user to Rapsodo. It does not tell that the user can publish the values.

**Usage Data (section 12).** Rapsodo also collects "Usage Data", which is "made available for review in the App(s) during your Membership period".

**Third parties (section 6).** The user shall not "provide or allow access to the System, the App(s), or any information contained therein to third parties". This is important for a published data set or report. It is also important for a service that gets a picture or a file (section 6.1 of this document).

**The account.** The terms have three sentences about a user who does not obey them:

- Section 3: Rapsodo can "suspend or terminate an Account", for example if "the Registered User violates any of these Terms".
- Section 6: unauthorized use "may result in the termination of your or your Registered Users’ Account(s) and access to the System and/or the App(s)".
- Section 10: Rapsodo can "change, suspend, or discontinue your access to the System or any parts thereof at any time, with or without notice". It decides this "in our sole discretion".

Thus the risk of a method is not only that the method stops. The user can also lose the account and the data in it. Section 8.3 has a line for this.

**The end of the membership.** "Upon termination of your Membership, Rapsodo may continue to store your User Content, but you will not be able to access it." (section 9). Section 12 tells that Rapsodo then has no more obligation to store the data or to make it available, except where a law requires it. The check list has step 19 for this.

**A right to a file.** The privacy policy tells of commitments "to review, correct or delete information" of an account [S31]. A right to get the shot data as a file was not found in the two texts (step 2, question 1).

### 7.4 A copy of the R-Cloud table

- **By hand** (a person reads the table and writes the values, or marks and copies it in the browser). No sentence that names this was found. The sentences about "Rapsodo Content", third parties and benchmarking stay important, as for typing.
- **With a tool** (a script or an extension of the browser reads the page). The sentence about "data mining, robots, screen scraping or similar data gathering and extraction tools" is about tools of this type.

If a sentence applies to a method is a decision of the owner, not of this document.

### 7.5 The licences of the projects

FlopShot has the licence GPL-3.0 (file `LICENSE`). This decides only if FlopShot can use the code of another project. It does not change the terms of Rapsodo.

| Licence | Projects | Use of the code in FlopShot |
| --- | --- | --- |
| GPL-3.0 | springbok, OpenGolfSim, adamkoehler1990 | Compatible. The copyright notices must stay. FlopShot could then not change to a licence that is not compatible with GPL-3.0. |
| MIT | rowengb, Duwaynef | Compatible. The text of the licence and the copyright notice must stay. The licence file of Duwaynef has no name of the owner. |
| No licence file found | tballes8/nwc-golf [S15], matthewhong29 [S24] | No permission. FlopShot must not use the code. |

To read about a method is not a copy of code. This document contains no code of these projects.

## 8. Comparison

### 8.1 Typing (the method that exists)

Issue #140 makes the reference panel: the user types the values of the MLM2PRO after each shot.

- **Data:** each value that the screen shows, with the sign or the letter of the screen.
- **Match:** the panel opens for the last record. No match is necessary. The user also marks "no reading".
- **Cost:** the time of the user. The target of issue #140 is less than 20 s for each shot. Nobody measured it.
- **Reliability:** typing errors. The panel shows a warning for a value outside the usual range.
- **Terms:** a person reads the own screen. The sentences about benchmarking, the "Rapsodo Content" and third parties apply possibly (section 7.3).

### 8.2 Middle ways

1. **Type only the values that FlopShot compares.** FlopShot sends five values to OpenGolfSim: the ball speed, the two launch angles, the spin rate and the spin axis ([OpenGolfSim output](opengolfsim-output.md)). With only these values, or without the spin if the ball is not an RPT ball, the user types less. The format permits missing fields. This needs nothing from Rapsodo.
2. **Type the values after the session from the session history.** Rapsodo tells for the new app: "Session review shows per-shot spin and averages." [S4] It also tells that golfers can "review previous sessions" with the function "Activity" [S32]. The user can then hit without a stop. But the match is by the sequence, and the user must note the shots without a reading. If the history shows all 15 values of each shot, and a time for each shot, was not found.
3. **Type one value after each shot, and import the other values later.** This is a proposal of this document for method A or D. The user types only the carry (or marks "no reading") after each shot. The import then finds the line of the file with the same carry near the same position in the sequence. The carry is a good value for this: the two sides of the match are from Rapsodo. The match does not use a FlopShot value, thus it does not make the comparison look better than it is. One missed shot does not move all the other shots. Issue #142 must decide this. Two shots with the same carry one after the other need the sequence. **A fact against this proposal:** the new app 2.2.1 has the correction "Apex and carry now match between the session and Activity." [S4] Thus the carry on the screen and the carry in the history could be different before this version. If they are the same now, also in the export, is not confirmed. Steps 8 and 11 examine it. If they are different, the carry is not a sure key.
4. **Copy the table of the shots from R-Cloud by hand.** Another person tells of R-Cloud: "your session data appears in table form. Copying the table out of the browser into a spreadsheet is manual and tedious, but it works for a session or two." [S14] A second page tells: "the data is displayed in table format that can be manually captured" [S25]. The match is by the sequence, as in item 2. This needs R-Cloud, possibly with a membership (section 3.2). The columns of the table were not found (step 13). Section 7.4 gives the sentences of the terms for a copy by hand and with a tool.

### 8.3 Table of the methods

| Subject | Typing | A: R-Cloud export | B: Bluetooth connector | C: screen reading | D: partner program |
| --- | --- | --- | --- | --- | --- |
| Exists on 25 December 2026 | Yes (issue #140) | The sources do not agree | As programs of other persons; firmware 6.0.6 not known | As programs of other persons, for the legacy app; the new app not known | Yes; firmware 6.0.6 not known |
| Measured values (8) | All that the screen shows | 8 in the program of 2026 | 6 (no club path, no attack angle) | 6 or fewer in the projects | Ball data only for GSPro |
| Calculated values (7) | All that the screen shows | 6 (no shot type) | None | 5 in one project | Not known if they are from Rapsodo |
| Signs and units | From the screen | Not in the file (units); signs not known | Numbers with a sign in the code; not compared with the screen | From the screen | Of the partner program |
| Live | Yes | No | Yes | Yes | File after the session |
| Match | Not necessary | Sequence, no time found | Time | Time of the change | Sequence, time not found |
| Missed shots | The user marks them | Probably not in the file | Possibly visible | Not visible | Not found |
| Membership | Only for spin, club path and attack angle | As typing. For R-Cloud: the sources do not agree. For the export: not known | Yes, and an authorisation each 24 hours | As typing | Yes, and an authorisation each 24 hours |
| Other money | None | None | None | None found | The partner program, for example $250 per year |
| Work to build (estimate) | Done in issue #140 | Small to medium (issue #142) | Large | Medium | Small to medium (issue #142) |
| Work to keep (estimate) | None | Small | Large | Large | Small |
| Terms of Rapsodo (section 7) | Benchmarking, data and third parties: not clear | No sentence against the function found. For the data: as typing. | Six sentences of section 7.2 can apply. For the data: as typing. | Four sentences of section 7.2 can apply. For the data: as typing. | The connection is a function of Rapsodo. For the data: as typing. |
| Risk for the account (section 7.3) | Only if one of the sentences about the data applies | As typing. More if a script gets the files. | The account can end, if Rapsodo decides that a sentence applies | The account can end, if Rapsodo decides that a sentence applies | As typing |

The fields of `reference.json` in the public sources:

| Field | A, 2024 [S11] | A, 2026 [S15] | B [S18] [S20] | C, 2023 [S23] | C, [S24] | D, E6 [S15] |
| --- | --- | --- | --- | --- | --- | --- |
| `ball_speed` | Yes | Yes | Yes | Yes | Yes | Yes |
| `club_speed` | Yes | Yes | Yes | Yes | No | "head speed": possibly not a value of the MLM2PRO (section 6.2) |
| `launch_angle` | Yes | Yes | Yes | Yes | Yes | Yes |
| `launch_direction` | Yes | Yes | Yes | Yes | Yes | Yes |
| `spin_rate` | No | Yes | Yes | Yes | No | As back spin and side spin |
| `spin_axis` | No | Yes | Yes | Yes | No | As back spin and side spin |
| `carry` | Yes | Yes | No | No | Yes | Yes |
| `total` | Yes | Yes | No | No | Yes | Yes |
| `side_carry` | Yes | Yes | No | No | Yes ("side") | No |
| `apex` | Yes | Yes | No | No | Yes ("height") | Yes |
| `descent_angle` | Yes | Yes | No | No | Yes | No |
| `smash_factor` | Yes | Yes | No | No | No | No |
| `club_path` | No | Yes | No | No | No | No |
| `attack_angle` | No | Yes | No | No | No | No |
| `shot_type` | No | No | No | No | No | No |

### 8.4 Recommendation

**This is a recommendation, not a decision.**

1. Type the values, as issue #140 does it. Use the first middle way of section 8.2 if the time is too long.
2. Do the check list. If R-Cloud has the export (steps 9 to 12), use method A for issue #142, with one typed value for each shot (section 8.2, item 3). This is only good if the carry is the same in the two places.
3. Do not build method B or C. The terms have sentences that can apply to them, and the account is possibly at risk (section 7.3). Rapsodo can stop them with each update. They give fewer values than the export. Change this only if Rapsodo agrees in writing (step 2).
4. Do not buy a partner program only for this. If the owner has one, method D is the second choice for the measured ball values. If this method operates with firmware 6.0.6 is not known (section 3.3).

This recommendation does not include the firmware update. The owner decides about it in step 17.

## 9. Check list for the owner

These steps use the real device, the phone or tablet, and the account of the owner. Each step uses only functions that Rapsodo or a partner gives. No step compares the MLM2PRO with FlopShot. Do not install a connector. Do not mirror the screen. Do not use a program or a script to read the app or R-Cloud. Write the values by hand.

Write the answers in a comment of issue #141. Do not write the name, the e-mail address, the account name or the serial number. The steps ask for names of columns, units and signs, not for the values of your shots. Section 7 gives the sentences of the terms about information for third parties: you decide what you publish.

A file of an export possibly has the name of the user in the first line (section 4.2). Do not put a real file on GitHub before you removed the name.

**Do not install a firmware update before step 17.** The steps 1 to 16 examine the state before the update, and the update cannot be undone. This is only the sequence of the steps, not a recommendation to wait: you can go to step 17 at each time. If the device already has firmware 6.0.6 or a later version, do all the steps with it, but not steps 17 and 18. If the app does not permit a session without the update, write this down and go to step 17 first.

### Part 1: before the first session

| Step | Do this | Write down | Question that it answers |
| --- | --- | --- | --- |
| 1 | Find the versions. In the new app: "Settings → App Settings: your app and firmware versions are at the bottom" [S1]. In the legacy app, the version is on the page of the device. For a new device, connect it one time first. The facts for this step are below this table. | The app that you use, its version, and the firmware version. If the app offers an update: the version and its text. If the app operates without the update. | 3.3: which firmware the device has, and if the new app operates with it |
| 2 | **You can do this step or not do it. You decide.** Send the questions below to the support of Rapsodo. Read the effects first: they are before the text. An answer takes time, thus the step is early. | If you sent it, with the date. The answer, with its date. Do not publish the name of the person. | 3.3, 4.1, 5.1 and 7 |
| 3 | Read the public pages again: the terms [S6], the licence agreement in the app, the plans [S3] and the updates [S4]. Look at the issue lists of [S17] and [S20] for a report about your firmware. If you have E6 CONNECT, look for its help about an export. | The date of the terms, if there is one, and each difference from section 7. What "Session Detail" is, if the page tells it. If the page now gives one number for the firmware limit. Reports about connectors. | 7, 4.1, 3.3 and 6.2 |
| 4 | Look at the plan of your account in the app. Do not start the trial before step 5 is done. The trial starts with the checkout, and it cannot be paused. Start it only when you have the time for the parts 2 to 4. It renews automatically: note the last day to cancel. | The plan, the length and the last day of the trial, the price | 3.2 |
| 5 | Without a membership (before the trial): hit 3 shots in the practice mode, which is free [S1]. Wait for the upload. Sign in to R-Cloud (`https://golf-cloud.rapsodo.com`) with the browser of a PC. Look if the session and an export function are there. Then start the trial or the membership, if you want it. | R-Cloud opens without a membership: yes or no. The session is there: yes or no. Export function: yes, no or locked. | 3.2 and 4.3: does R-Cloud need a membership, and which plan has the export |

The facts for step 1:

- "The firmware version appears after a device has been connected at least once." [S1]
- "The first connection must be made over a Wi-Fi network with internet access (Local Network). This activates your device." The app possibly asks you to register the device to your account [S1]. These sentences are in the general part of the FAQ about the new app.
- Two apps exist. Rapsodo tells that the new app is "Available for both MLM2PRO and MLM2XPRO launch monitors" [S32]. The legacy app has the mark "(FINAL VERSION)" and does not connect to a device with firmware 6.0.6 [S4]. Thus a device with firmware 6.0.6 needs the new app.
- Which app a device with an older firmware needs was not found. Try the new app first, because it is the app of the other steps. Install the legacy app only if the new app does not operate with the device.

#### The question to Rapsodo (step 2)

Effects that you must know before you send it:

- Rapsodo then knows, from your account or your address, that you compare the values of the MLM2PRO with a different device. It also knows that you ask about a program that reads the screen.
- The terms tell in section 10: "We may change, suspend, or discontinue your access to the System or any parts thereof at any time, with or without notice, if we, in our sole discretion, determine that" one of four cases is true. The first case is that "you or any of your Registered Users are or have been in violation of these Terms" [S6].
- Rapsodo can answer "no" to question 4 or 5. Then the owner has a decision to make about the milestone.
- Device logs can go with the message from the new app: "Connect your device first if you want your device logs included." [S1] The PC app adds data without a question: "Your app version, device details and connection status are added to your request automatically." [S1]
- If you do not send it, the questions stay open. You can also send only some of the questions.

The new app has the function in "Settings → App Settings → Contact Support" [S1]. The page of Rapsodo for contact has a form [S1].

The text:

> I own an MLM2PRO. I develop a launch monitor as an open-source project. I want to compare its values with the values of my MLM2PRO for my own shots.
>
> 1. Can I export the data of a session as a CSV file from R-Cloud? Your FAQ tells that there is no export, and your product page tells "data export". Which plan do I need for R-Cloud and for the export? If there is no export, how can I get my shot data as a file?
> 2. Does the file have a time for each shot?
> 3. Is there an official interface (API or SDK) for my own program to receive my own shots?
> 4. Do your terms permit that I compare the values of the MLM2PRO with a different device, and that I publish the differences?
> 5. Do your terms permit that my own program reads the numbers from the screen of your app?
> 6. Your page of the updates gives firmware 6.0.6 and firmware 6.0.9 for the end of the connection to the MLM2PRO App. Which number is correct?
> 7. Do GSPro, E6 CONNECT and Awesome Golf operate with an MLM2PRO that has this firmware?

### Part 2: one test session with a list on paper

| Step | Do this | Write down | Question that it answers |
| --- | --- | --- | --- |
| 6 | Look at the settings of the app: the unit system, the ball type, net or range. Set the ball type to RPT for the RPT balls. | Each setting and the units that you can select for the speed, the distance and the apex | 4.2: the units of the file |
| 7 | Select the net setting and hit into a net. Hit 10 shots with an RPT ball. Then hit 5 shots with a normal ball and the correct ball type. Use two clubs. Try to have shots that start and curve to the two sides. After each shot, write the time of a clock with seconds and all the values, as the screen shows them. If the device does not read a shot, write "no reading" with the time. | For each value: the digits, the unit, and a minus sign or the letter L or R. If "Shot Type" is there. The spin fields with a normal ball. What the app shows for a shot without a reading ("Invalid Shot", "-" or nothing). The number of values that you see at the same time. The time between the shot and the numbers. | 3.1, 3.2, 6.1 and the open signs of section 5.10.6 of the format |
| 8 | End the session. Open the session history of the app (in the new app: "Activity"). Compare five shots with your list. **Compare the carry of all the shots.** | If each shot has all 15 values. If each shot has a number or a time, and if the time has seconds. If the shots without a reading are there. If the carry or a different value is not the same as on your list. If you can type from this page more quickly than after each shot. | 8.2, items 2 and 3 |

### Part 3: R-Cloud, the export and the table

| Step | Do this | Write down | Question that it answers |
| --- | --- | --- | --- |
| 9 | Wait until the app shows that the session is uploaded. Open the session in R-Cloud, with the membership or the trial. Look for a function to export data (not videos). Look on the list of the sessions, on the page of the session and in each menu. | The exact words and the position of the function. If there is none: "no export", with the date and the plan. Then go to step 13. | 4.1: does the export exist |
| 10 | Use the function by hand one time. **Give the file a new name immediately:** all the exports of one day possibly have the same name [S15]. Keep the original file. Open a copy in a text editor. | The first name of the file and the file type. The first lines without your name. All the column names in their sequence. The separator and the decimal sign. Lines that are not shots (for example averages). | 4.2 |
| 11 | Compare the file with your list from step 7, shot for shot. **Compare the carry of all the shots.** | For each column: the unit, the sign (left, right, up, down) and the digits against the screen, and how an empty value looks (empty, 0, "-"). If there is a time for each shot, and its resolution and time zone. If the shots without a reading are there. If the sequence and the carry are the same. What "Club Data Est Type" contains, if it is there. | 4.2, 4.3 and 8.2, item 3: the match and the signs |
| 12 | Change the unit system in the app and export the same session again. Then delete one test shot in R-Cloud or in the app, if the page has this function, and export again. Give each file a new name immediately. | If the numbers change with the unit system. If the shot numbers move after the deletion. If each new file had the same name. | 4.2: is the unit fixed; 4.3 |
| 13 | Do this with or without an export. Look at the table of the shots on the page of the session in R-Cloud. Do not use a program or a script to copy it. | All the column names in their sequence, with the units and the signs. If each shot has a number or a time. If the shots without a reading are there. If the carry is the same as on your list. | 8.2, item 4: can a person copy the table |

### Part 4: the partner programs

| Step | Do this | Write down | Question that it answers |
| --- | --- | --- | --- |
| 14 | Open the tab "Play" and look at the list "3rd Party". Do not connect a program that you do not have. | All the names of the list. If OpenGolfSim is there. Each text about other programs, the membership and the 24 hours. | 5.1 |
| 15 | Only if you have a licence or a free version of a partner program: authorise it in the Rapsodo app and connect it as its guide tells. Hit 5 shots. Keep your list on paper. | What the Rapsodo app shows during the connection. If it can stay open. If the shots are later in R-Cloud. If the connection operates with your firmware (write the version). | 3.3, 5.3, 6.2 |
| 16 | Only after step 15: export the session of the partner program with its own function. | The column names, the units and a time for each shot. If a shot without a reading is there. If the carry and the club speed are the same as the values of Rapsodo in R-Cloud. | 6.2: the source of the distances |

### Part 5: the decision about the firmware

| Step | Do this | Write down | Question that it answers |
| --- | --- | --- | --- |
| 17 | Read the facts below this table. **Decide if and when you install the firmware update. The owner decides: this document gives no recommendation.** Before an update, wait until all the sessions are uploaded. If there is an export, also export the sessions that you need. | Your decision, the date, and the version that the app offers | 3.3 |
| 18 | Only after an update: do steps 1, 7 and 8 again with 5 shots. If you did steps 9 to 11 or steps 15 and 16, do them again with these shots. | The new versions. If the partner program connects. Each difference in the screen, the history and the files. | 3.3, 4.2 and 6.2 |

The facts for step 17. The words of Rapsodo for this firmware are in section 3.3.

What you can lose by the update:

- **The way back.** "Updates can't be undone." [S4]
- **The legacy app.** The device "no longer connects to the MLM2PRO App" [S4].
- **Possibly the partner programs (method D).** The note tells that the device "connects only to the Rapsodo Golf App and Rapsodo PC App" [S4]. A correction for "Third-Party Apps" in the same firmware is a sign against this. Which text is correct was not found.
- **Possibly the connectors of other persons (method B).** The same note, and the "Session Encryption", are signs for this [S4]. A report about a connector with this firmware was not found.
- **Equal conditions for the reference data.** Sessions before and after the update have different firmware (section 3.3).
- **Data on the phone.** Rapsodo tells: "firmware updates do not erase your session or account data. It is recommended to sync your data to the cloud before updating just in case." [S1]

What you can lose by a wait:

- **The correction of the ball speed.** "Ball speed no longer reads low on some full swings." [S4] Which swings, and how much, was not found.
- **The correction of the club speed.** "Club speed no longer shows 0 on good shots or appears on dry swings." [S4]
- **More data for each shot.** "The device captures more data per shot, for more accurate numbers across a session." [S4]
- **The information about a missed shot.** "Failed shots show in the app right away, so the golfer isn't left waiting." [S4]
- **The state that Rapsodo advises.** "For best results, always keep both the Rapsodo Golf app and your device firmware up to date." [S1]
- **Possibly functions of the apps.** The PC app 1.18 tells "MLM2PRO units on firmware 6.0.6 are fully supported." [S4] If the newest apps operate completely with an older firmware was not found.

What is not known: if the limit is 6.0.6 or 6.0.9, and if the app makes the update necessary for a session. The FAQ tells in general: "Firmware updates are required to ensure you device runs smoothly" [S1].

### Part 6: before the trial or the membership ends

| Step | Do this | Write down | Question that it answers |
| --- | --- | --- | --- |
| 19 | Do this before the last day that you noted in step 4. Export all the sessions that you need, and give each file a new name. If there is no export, write down the values by hand. The facts are below this table. | If all the sessions are saved, and the date. If you look again after the end: what R-Cloud and the app still show. | 3.2: what stays without a membership |

The facts for step 19:

- The terms tell in section 9: "Upon termination of your Membership, Rapsodo may continue to store your User Content, but you will not be able to access it." [S6]
- Another person tells: "If your membership lapses, you lose access to your cloud session history" [S14].
- The table of the plans tells of 100 saved shots in the free plan [S3]. If old sessions of a trial stay visible in the free plan was not found.

### What the results decide

| Result | Next work |
| --- | --- |
| The export exists with the measured values (steps 9 to 11) | The owner decides about method A. Issue #142 can start with the real file. |
| The export exists with a time for each shot (step 11) | Issue #142 can match by the time. The typed carry is not necessary. |
| The carry is not the same on the screen, in the history or in the file (steps 8, 11 and 13) | The carry is not a sure key for the match. Issue #142 needs a different value or only the sequence. |
| R-Cloud or the export exists only with a membership (steps 5 and 9) | The owner decides if the membership is worth its price. It is necessary for the spin, the club path and the angle of attack in all cases. |
| No export, but R-Cloud has a complete table (step 13) | Copy the table by hand (section 8.2, item 4), or type after each shot |
| No export, but the history has all the values (step 8) | Type after the session (section 8.2, item 2), or after each shot |
| No export, no complete table and no complete history | Type after each shot. Issue #142 has no file to read. |
| Partner programs do not operate with the new firmware (steps 2, 3 and 18) | Method D is not possible with this firmware |
| Rapsodo gives an interface or a permission (step 2) | A new issue for method B or C with the written answer |
| Rapsodo does not permit the comparison or its publication (step 2) | A decision of the owner about the milestone, before a report with MLM2PRO values is published |

## 10. What is not known

| Question | Step |
| --- | --- |
| Which firmware the device has, and if the new app operates with it | 1 |
| If the firmware limit is 6.0.6 or 6.0.9 | 2 (question 6), 3 |
| If the partner programs operate with the new firmware | 2 (question 7), 18; with the firmware before the update: 15 |
| If the connectors operate with the new firmware | 3 (public reports only: the owner installs no connector) |
| If and when to install the firmware update | 17, the owner decides |
| If the terms or the licence agreement changed, and their date | 3 |
| What the function "Session Detail" is | 3 |
| If R-Cloud opens without a membership | 2 (question 1), 5 |
| If R-Cloud has a data export for the account of the owner, and with which plan | 2 (question 1), 5, 9 |
| If Rapsodo gives the shot data as a file in a different way | 2 (question 1) |
| The length and the price of the trial and of the plan for the account | 4 |
| What stays visible after the end of the membership | 19 |
| The columns, the units, the signs and the digits of the current file | 6, 10, 11, 12 |
| The meaning of "Club Data Est Type" | 11 |
| If the table of R-Cloud has all the values | 13 |
| If the file, the table or the history has a time for each shot | 2 (question 2), 8, 11, 13 |
| If the carry is the same on the screen, in the history, in the table and in the file | 8, 11, 13 |
| How a shot without a reading looks in the app, in the history, in the table and in the file | 7, 8, 11, 13, 16 |
| If the app shows the field "Shot Type" for the MLM2PRO | 7 |
| If the screen shows a sign or the letters L and R | 7 |
| If the device shows a spin without an RPT ball | 7 |
| How many values the app shows at the same time, and how long after the shot | 7 |
| Which partner programs the app names | 14 |
| If the shots of a partner program go to R-Cloud | 15 |
| If E6 describes its export | 3 |
| The columns of a partner program, a time for each shot, and if its distances and its club speed come from Rapsodo | 16 |
| If Rapsodo gives an interface or permits a method | 2 (questions 3 and 5) |
| If the comparison is "benchmarking" in the terms, and if a publication is permitted | 2 (question 4), and the owner |
| The real time to type the values of a shot | No step: issue #140 |

## 11. Sources

All the pages were read on 25 December 2026. "Direct" tells that the program read the text of the page and compared the quotations with it. "Summary" tells that a web tool gave only a summary of the page: this document has no quotation from it.

| Mark | Publisher | Page | Read |
| --- | --- | --- | --- |
| [S1] | Rapsodo | FAQ, "Frequently Asked Golf Questions" | Direct |
| [S2] | Rapsodo | Product page of the MLM2PRO | Direct |
| [S3] | Rapsodo | Page of the memberships, table for the MLM2PRO | Direct |
| [S4] | Rapsodo | "Rapsodo Golf App & Firmware Updates" | Direct |
| [S5] | Rapsodo | Article about GSPro | Direct |
| [S6] | Rapsodo | Terms of use | Direct |
| [S7] | Rapsodo, in the App Store of Apple | The new app "Rapsodo Golf" | Direct |
| [S8] | Rapsodo, in the App Store of Apple | The legacy app "Rapsodo MLM2PRO" | Direct |
| [S9] | Another person | Copy of the press text of Rapsodo of December 2023. The original page (`globenewswire.com`) gave the error 403. | Direct |
| [S10] | Another person | Golficity, "Rapsodo Golf Adds R-Cloud for MLM, MLM2PRO Users" | Direct |
| [S11] | Another person | Program that reads an export file, with a comment that shows a file | Direct |
| [S12] | Another person | GolfLink, review of the MLM2PRO | Direct |
| [S13] | Another person | SimSights, "Rapsodo Export Guide". The page sells a service. | Direct |
| [S14] | Another person | Matrix, "How to Get Your Shot Data Out". The page sells an app. | Direct |
| [S15] | Another person | Program tballes8/nwc-golf: README, `js/parse.js`, `tests/run.mjs` | Direct. Dates of the changes: summary. |
| [S16] | Another person | Pickle Shot, guide about export and partner programs, 27 September 2026 | Direct |
| [S17] | Another person | springbok: README, source, licence | Direct. Issues and discussion: summary. |
| [S18] | OpenGolfSim | Connector: README, source, licence | Direct. List of files and changes: summary. |
| [S19] | Another person | Duwaynef: README, licence | Direct |
| [S20] | Another person | adamkoehler1990: README, credits, source, licence | Direct. Dates of the changes: summary. |
| [S21] | OpenGolfSim | Help pages | Direct |
| [S22] | Awesome Golf | Page about the Rapsodo MLM2PRO app | Direct |
| [S23] | Another person | rowengb: README, `settings.json`, licence | Direct |
| [S24] | Another person | matthewhong29: README | Direct |
| [S25] | Another person | FlushLab, "Rapsodo MLM2PRO Data Explained", March 2026. The page is of an app with the text "Every feature free". | Direct |
| [S26] | Another person | SHOTMETRICS, GSPro export. The page sells a service. | Direct |
| [S27] | GSPro | List of changes | Direct |
| [S28] | Awesome Golf | "How to Download Your Shot Stats" | Direct |
| [S29] | Another person | Top Shelf Golf, guide for the MLM2PRO with GSPro. The page is of a shop. | Direct |
| [S30] | Rapsodo | User manual of the MLM2PRO (PDF) | Direct |
| [S31] | Rapsodo | Privacy policy | Direct |
| [S32] | Rapsodo (Canada) | Article about the new app | Direct |

Pages that the program could not read:

- The help centre of Rapsodo (`rapsodo.zendesk.com`, "MLM2PRO and MLM Troubleshooting Guide"): error 403. The text of a web search tells that this page also denies a CSV export. This was not examined.
- The connection guide of GSPro for the MLM2PRO (`gspro.document360.io`): no text.
- The page of E6 about the MLM2PRO (`trugolf.zohodesk.com`): only a summary. It also tells of an authorisation for 24 hours.
- R-Cloud: the pages need an account. The program did not sign in.

[S1]: https://rapsodo.com/pages/frequently-asked-golf-questions-faq
[S2]: https://rapsodo.com/products/mlm2pro-mobile-launch-monitor-golf-simulator
[S3]: https://rapsodo.com/pages/rapsodo-golf-memberships
[S4]: https://rapsodo.com/pages/rapsodo-golf-app-firmware-updates
[S5]: https://rapsodo.com/blogs/golf/rapsodo-mlm2pro-now-integrates-with-gspro
[S6]: https://rapsodo.com/pages/terms-of-use
[S7]: https://apps.apple.com/us/app/rapsodo-golf/id6756574496
[S8]: https://apps.apple.com/us/app/rapsodo-mlm2pro/id1659665092
[S9]: https://www.thetechoutlook.com/press-release/rapsodo-launches-golf-app-update-introducing-new-features-to-premium-members/
[S10]: https://golficity.com/rapsodo-golf-adds-r-cloud-for-mlm-mlm2pro-users/
[S11]: https://gist.github.com/pblittle/1dcaa232b7beb1f2b6baa1ccf1ed3eba
[S12]: https://www.golflink.com/equipment/rapsodo-mlm2pro-review-2962388
[S13]: https://simsightsgolf.com/learn/devices/rapsodo
[S14]: https://matrixgolf.app/blog/export-rapsodo-mlm2pro-data
[S15]: https://github.com/tballes8/nwc-golf
[S16]: https://pickleshot.golf/guides/rapsodo-mlm2-pro-third-party-apps-data-export
[S17]: https://github.com/springbok/MLM2PRO-GSPro-Connector
[S18]: https://github.com/OpenGolfSim/MLM2PRO-OGS-Connector
[S19]: https://github.com/Duwaynef/MLM2PRO-BT-APP
[S20]: https://github.com/adamkoehler1990/mlm2pro-gspro-connector
[S21]: https://help.opengolfsim.com/desktop/shot-data/launch-monitor/
[S22]: https://www.awesome-golf.com/en/docs/reference/launch-monitors/apps/rapsodo-mlm2pro
[S23]: https://github.com/rowengb/GSPro-MLM2PRO-OCR-Connector
[S24]: https://github.com/matthewhong29/KH-golf-shot-tracker
[S25]: https://flushlabgolf.com/blog/blog-rapsodo.html
[S26]: https://shotmetrics-landing.pages.dev/resources/gspro-simulator-export/
[S27]: https://gsprogolf.com/change-log.html
[S28]: https://www.awesome-golf.com/en/docs/guides/how-to-download-shot-stats
[S29]: https://topshelfgolf.com/blogs/golf/how-to-set-up-mlm2pro-with-gspro
[S30]: https://cdn.shopify.com/s/files/1/0628/8710/0602/files/Rapsodo_MLM2PRO_User_Manual.pdf
[S31]: https://rapsodo.com/pages/rapsodo-privacy-policy
[S32]: https://rapsodo.ca/blogs/golf/the-new-rapsodo-golf-app-a-better-connection-to-your-game
