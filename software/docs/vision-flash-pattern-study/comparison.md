# Flash pattern study: comparison tables

The command `python -m flopshot.synth.study.flashpattern.compare` makes this file from `summary.csv` and `variants.csv` of the folders `reference`, `opt1`, `opt2`, `opt3`, `join` and `multi` (tables 1 to 5), and from `summary.csv` of the folder `heldout` (table 6). Do not change it by hand. The contract (`contract.md`) gives the meaning of each column. Each pair of numbers is the value at 0.5 m and at 0.7 m.

## 1. Chips (100 shots, 5 m/s to 33 m/s), the start that each row names

Strict: a result from two cameras, the three errors inside the targets of Vision 4, the three values with the status `measured`. Loose: the three errors inside the targets.

| Variant | Start | Radar case | Strict pass of 100 | Loose pass of 100 | Slowest strict pass (m/s) | Lowest speed, 95 % rule (m/s) |
| --- | --- | --- | --- | --- | --- | --- |
| reference | radar | none | 38 / 23 | 76 / 55 | 17.51 / 25.59 | 32.88 / 32.88 |
| reference | mic | none | 44 / 33 | 73 / 72 | 11.53 / 14.9 | - / - |
| reference | mic-late | none | 33 / 47 | 63 / 72 | 11.32 / 12.84 | 32.88 / 32.88 |
| opt1-fix-2500x8 | radar | none | 58 / 46 | 82 / 78 | 10.4 / 17.51 | 32.88 / 32.88 |
| opt1-fix-4400x7 | radar | none | 72 / 75 | 84 / 80 | 9.326 / 9.94 | 32.88 / 27.34 |
| opt1-t3 | radar | exact | 84 / 75 | 94 / 97 | 5.175 / 8.43 | 32.88 / 32.88 |
| opt1-t3 | radar | err10 | 84 / 75 | 94 / 97 | 5.175 / 8.43 | 32.88 / 32.88 |
| opt1-t3 | radar | err20 | 83 / 74 | 94 / 97 | 5.175 / 8.43 | 32.88 / 32.88 |
| opt1-t3 | radar | absent-slowest | 77 / 64 | 87 / 96 | 5.175 / 8.43 | 32.88 / 32.88 |
| opt1-t3 | mic | absent-slowest | 15 / 6 | 92 / 94 | 5.175 / 19.67 | - / - |
| opt1-t3 | mic-late | absent-slowest | 47 / 46 | 64 / 77 | 9.326 / 9.326 | - / 32.88 |
| opt1-t3x4 | radar | exact | 88 / 87 | 95 / 96 | 5.175 / 5.175 | 32.88 / 32.88 |
| opt1-t3x4 | radar | err10 | 88 / 87 | 95 / 96 | 5.175 / 5.175 | 32.88 / 32.88 |
| opt1-t3x4 | radar | err20 | 87 / 86 | 95 / 96 | 5.175 / 5.175 | 32.88 / 32.88 |
| opt1-t3x4 | radar | absent-slowest | 74 / 71 | 83 / 91 | 5.175 / 5.175 | - / 32.88 |
| opt1-t3x4 | mic | absent-slowest | 11 / 10 | 87 / 96 | 14.9 / 19.67 | - / - |
| opt1-t3x4 | mic-late | absent-slowest | 40 / 46 | 59 / 77 | 9.326 / 9.326 | - / 32.88 |
| opt1-t4 | radar | exact | 89 / 86 | 95 / 96 | 5.175 / 5.175 | 32.88 / 32.88 |
| opt1-t4 | radar | err10 | 89 / 86 | 95 / 96 | 5.175 / 5.175 | 32.88 / 32.88 |
| opt1-t4 | radar | err20 | 88 / 83 | 95 / 95 | 5.175 / 5.175 | 32.88 / 32.88 |
| opt2-geo10 | radar | none | 27 / 45 | 91 / 90 | 5.175 / 5.175 | - / - |
| opt2-geo8 | radar | none | 21 / 56 | 91 / 90 | 5.715 / 10.29 | - / - |
| opt2-mix10 | radar | none | 67 / 60 | 90 / 89 | 5.715 / 5.715 | 32.88 / 32.88 |
| opt2-mix10 | mic | none | 46 / 28 | 86 / 84 | 7.376 / 9.326 | - / - |
| opt2-mix10 | mic-late | none | 46 / 43 | 77 / 77 | 11.83 / 11.83 | 32.88 / 32.88 |
| opt2-mix8 | radar | none | 72 / 75 | 93 / 89 | 7.95 / 8.43 | 32.88 / 32.88 |
| opt2-mix8 | mic | none | 55 / 48 | 85 / 86 | 7.376 / 8.257 | - / - |
| opt2-mix8 | mic-late | none | 51 / 57 | 77 / 77 | 9.94 / 9.94 | 32.88 / 32.88 |
| opt3-always-p16 | radar | none | 65 / 67 | 91 / 95 | 7.661 / 9.94 | 32.88 / - |
| opt3-always-p16 | mic | none | 18 / 23 | 92 / 93 | 6.137 / 8.257 | - / - |
| opt3-always-p16 | mic-late | none | 50 / 54 | 77 / 83 | 7.376 / 8.742 | 32.88 / 32.88 |
| opt3-always-p20 | radar | none | 64 / 54 | 94 / 93 | 7.661 / 9.94 | 32.88 / 32.88 |
| opt3-hybrid-p16 | radar | exact | 69 / 71 | 91 / 95 | 7.661 / 9.94 | 32.88 / 32.88 |
| opt3-hybrid-p16 | radar | err10 | 69 / 70 | 91 / 95 | 7.661 / 9.94 | 32.88 / 32.88 |
| opt3-hybrid-p16 | radar | err20 | 66 / 70 | 91 / 95 | 7.661 / 9.94 | 32.88 / 32.88 |
| opt3-oneframe-8x4000 | radar | none | 70 / 73 | 86 / 78 | 11.32 / 9.94 | 32.88 / 32.88 |
| join-4400x7 | mic | none | 27 / 22 | 95 / 95 | 5.175 / 8.43 | - / - |
| join-4400x7 | mic-late | none | 59 / 59 | 78 / 85 | 7.376 / 8.257 | 32.88 / 32.88 |
| multi-1x4 | radar | none | 39 / 34 | 87 / 91 | 11.83 / 11.53 | 32.88 / - |
| multi-2x4 | radar | none | 39 / 38 | 87 / 91 | 11.83 / 7.661 | 32.88 / - |
| multi-2x4 | mic | none | 42 / 43 | 75 / 75 | 9.94 / 11.32 | - / - |
| multi-2x4 | mic-late | none | 27 / 45 | 63 / 71 | 10.4 / 11.32 | 32.88 / 32.88 |
| multi-3x4 | radar | none | 39 / 37 | 87 / 91 | 11.83 / 7.661 | 32.88 / - |
| multi-4x2 | radar | none | 40 / 29 | 90 / 91 | 13.6 / 7.95 | 32.88 / - |

## 2. Chips: strict pass in each band of ball speed (percent)

The bands have 15, 14, 14, 14, 14, 15 and 14 shots.

| Variant | Start | Radar case | Distance (m) | 5-9 | 9-13 | 13-17 | 17-21 | 21-25 | 25-29 | 29-33 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| reference | radar | none | 0.50 | 0 | 0 | 0 | 43 | 36 | 100 | 86 |
| reference | radar | none | 0.70 | 0 | 0 | 0 | 0 | 0 | 73 | 86 |
| reference | mic | none | 0.50 | 0 | 36 | 100 | 57 | 14 | 40 | 64 |
| reference | mic | none | 0.70 | 0 | 0 | 50 | 71 | 7 | 40 | 64 |
| reference | mic-late | none | 0.50 | 0 | 43 | 100 | 7 | 0 | 33 | 50 |
| reference | mic-late | none | 0.70 | 0 | 7 | 86 | 71 | 50 | 67 | 50 |
| opt1-fix-2500x8 | radar | none | 0.50 | 0 | 21 | 50 | 93 | 79 | 93 | 71 |
| opt1-fix-2500x8 | radar | none | 0.70 | 0 | 0 | 0 | 71 | 71 | 93 | 86 |
| opt1-fix-4400x7 | radar | none | 0.50 | 0 | 64 | 100 | 100 | 71 | 100 | 71 |
| opt1-fix-4400x7 | radar | none | 0.70 | 0 | 64 | 100 | 100 | 79 | 93 | 93 |
| opt1-t3 | radar | exact | 0.50 | 60 | 71 | 100 | 100 | 71 | 100 | 86 |
| opt1-t3 | radar | exact | 0.70 | 7 | 71 | 100 | 100 | 79 | 87 | 86 |
| opt1-t3 | radar | err10 | 0.50 | 60 | 71 | 100 | 100 | 71 | 100 | 86 |
| opt1-t3 | radar | err10 | 0.70 | 7 | 71 | 100 | 100 | 79 | 87 | 86 |
| opt1-t3 | radar | err20 | 0.50 | 60 | 71 | 100 | 100 | 71 | 100 | 79 |
| opt1-t3 | radar | err20 | 0.70 | 7 | 71 | 100 | 100 | 71 | 87 | 86 |
| opt1-t3 | radar | absent-slowest | 0.50 | 60 | 71 | 100 | 93 | 79 | 87 | 50 |
| opt1-t3 | radar | absent-slowest | 0.70 | 7 | 71 | 100 | 93 | 64 | 60 | 57 |
| opt1-t3 | mic | absent-slowest | 0.50 | 7 | 0 | 0 | 7 | 14 | 40 | 36 |
| opt1-t3 | mic | absent-slowest | 0.70 | 0 | 0 | 0 | 7 | 0 | 7 | 29 |
| opt1-t3 | mic-late | absent-slowest | 0.50 | 0 | 43 | 71 | 93 | 64 | 53 | 7 |
| opt1-t3 | mic-late | absent-slowest | 0.70 | 0 | 50 | 71 | 64 | 50 | 40 | 50 |
| opt1-t3x4 | radar | exact | 0.50 | 87 | 71 | 100 | 100 | 71 | 100 | 86 |
| opt1-t3x4 | radar | exact | 0.70 | 87 | 71 | 100 | 100 | 79 | 87 | 86 |
| opt1-t3x4 | radar | err10 | 0.50 | 87 | 71 | 100 | 100 | 71 | 100 | 86 |
| opt1-t3x4 | radar | err10 | 0.70 | 87 | 71 | 100 | 100 | 79 | 87 | 86 |
| opt1-t3x4 | radar | err20 | 0.50 | 87 | 71 | 100 | 100 | 71 | 100 | 79 |
| opt1-t3x4 | radar | err20 | 0.70 | 87 | 71 | 100 | 100 | 71 | 87 | 86 |
| opt1-t3x4 | radar | absent-slowest | 0.50 | 87 | 71 | 100 | 100 | 71 | 67 | 21 |
| opt1-t3x4 | radar | absent-slowest | 0.70 | 87 | 71 | 100 | 57 | 50 | 73 | 57 |
| opt1-t3x4 | mic | absent-slowest | 0.50 | 0 | 0 | 7 | 7 | 14 | 27 | 21 |
| opt1-t3x4 | mic | absent-slowest | 0.70 | 0 | 0 | 0 | 7 | 0 | 13 | 50 |
| opt1-t3x4 | mic-late | absent-slowest | 0.50 | 0 | 43 | 71 | 86 | 50 | 33 | 0 |
| opt1-t3x4 | mic-late | absent-slowest | 0.70 | 0 | 50 | 71 | 36 | 43 | 73 | 50 |
| opt1-t4 | radar | exact | 0.50 | 87 | 71 | 100 | 100 | 79 | 100 | 86 |
| opt1-t4 | radar | exact | 0.70 | 87 | 71 | 100 | 100 | 71 | 87 | 86 |
| opt1-t4 | radar | err10 | 0.50 | 87 | 71 | 100 | 100 | 79 | 100 | 86 |
| opt1-t4 | radar | err10 | 0.70 | 87 | 71 | 100 | 93 | 71 | 93 | 86 |
| opt1-t4 | radar | err20 | 0.50 | 87 | 71 | 100 | 100 | 79 | 93 | 86 |
| opt1-t4 | radar | err20 | 0.70 | 87 | 71 | 100 | 86 | 64 | 87 | 86 |
| opt2-geo10 | radar | none | 0.50 | 13 | 14 | 64 | 14 | 21 | 53 | 7 |
| opt2-geo10 | radar | none | 0.70 | 13 | 14 | 57 | 43 | 57 | 80 | 50 |
| opt2-geo8 | radar | none | 0.50 | 47 | 43 | 50 | 7 | 0 | 0 | 0 |
| opt2-geo8 | radar | none | 0.70 | 0 | 50 | 93 | 64 | 57 | 93 | 36 |
| opt2-mix10 | radar | none | 0.50 | 40 | 0 | 100 | 86 | 79 | 93 | 71 |
| opt2-mix10 | radar | none | 0.70 | 27 | 7 | 43 | 86 | 71 | 100 | 86 |
| opt2-mix10 | mic | none | 0.50 | 40 | 21 | 79 | 36 | 43 | 40 | 64 |
| opt2-mix10 | mic | none | 0.70 | 0 | 7 | 14 | 43 | 36 | 40 | 57 |
| opt2-mix10 | mic-late | none | 0.50 | 0 | 29 | 86 | 29 | 57 | 73 | 50 |
| opt2-mix10 | mic-late | none | 0.70 | 0 | 14 | 50 | 50 | 57 | 80 | 50 |
| opt2-mix8 | radar | none | 0.50 | 27 | 50 | 100 | 86 | 79 | 93 | 71 |
| opt2-mix8 | radar | none | 0.70 | 13 | 64 | 100 | 93 | 71 | 100 | 86 |
| opt2-mix8 | mic | none | 0.50 | 40 | 64 | 100 | 43 | 36 | 40 | 64 |
| opt2-mix8 | mic | none | 0.70 | 20 | 64 | 86 | 36 | 36 | 40 | 57 |
| opt2-mix8 | mic-late | none | 0.50 | 0 | 64 | 86 | 29 | 57 | 73 | 50 |
| opt2-mix8 | mic-late | none | 0.70 | 0 | 64 | 93 | 57 | 57 | 80 | 50 |
| opt3-always-p16 | radar | none | 0.50 | 27 | 64 | 100 | 57 | 50 | 73 | 86 |
| opt3-always-p16 | radar | none | 0.70 | 0 | 50 | 100 | 100 | 79 | 87 | 57 |
| opt3-always-p16 | mic | none | 0.50 | 20 | 7 | 0 | 7 | 14 | 33 | 43 |
| opt3-always-p16 | mic | none | 0.70 | 27 | 14 | 0 | 7 | 14 | 33 | 64 |
| opt3-always-p16 | mic-late | none | 0.50 | 20 | 36 | 43 | 93 | 57 | 53 | 50 |
| opt3-always-p16 | mic-late | none | 0.70 | 13 | 57 | 71 | 71 | 43 | 73 | 50 |
| opt3-always-p20 | radar | none | 0.50 | 40 | 64 | 100 | 14 | 50 | 93 | 86 |
| opt3-always-p20 | radar | none | 0.70 | 0 | 57 | 100 | 93 | 57 | 27 | 50 |
| opt3-hybrid-p16 | radar | exact | 0.50 | 27 | 64 | 100 | 57 | 50 | 100 | 86 |
| opt3-hybrid-p16 | radar | exact | 0.70 | 0 | 50 | 100 | 100 | 79 | 87 | 86 |
| opt3-hybrid-p16 | radar | err10 | 0.50 | 27 | 64 | 100 | 57 | 50 | 100 | 86 |
| opt3-hybrid-p16 | radar | err10 | 0.70 | 0 | 50 | 100 | 100 | 71 | 87 | 86 |
| opt3-hybrid-p16 | radar | err20 | 0.50 | 27 | 64 | 100 | 57 | 50 | 80 | 86 |
| opt3-hybrid-p16 | radar | err20 | 0.70 | 0 | 50 | 100 | 100 | 71 | 87 | 86 |
| opt3-oneframe-8x4000 | radar | none | 0.50 | 0 | 43 | 100 | 100 | 79 | 87 | 86 |
| opt3-oneframe-8x4000 | radar | none | 0.70 | 0 | 50 | 100 | 100 | 79 | 100 | 86 |
| join-4400x7 | mic | none | 0.50 | 80 | 7 | 0 | 7 | 14 | 27 | 50 |
| join-4400x7 | mic | none | 0.70 | 20 | 7 | 0 | 7 | 14 | 40 | 64 |
| join-4400x7 | mic-late | none | 0.50 | 40 | 43 | 71 | 86 | 50 | 73 | 50 |
| join-4400x7 | mic-late | none | 0.70 | 27 | 43 | 71 | 86 | 57 | 80 | 50 |
| multi-1x4 | radar | none | 0.50 | 0 | 7 | 36 | 29 | 36 | 80 | 86 |
| multi-1x4 | radar | none | 0.70 | 0 | 7 | 0 | 29 | 43 | 87 | 71 |
| multi-2x4 | radar | none | 0.50 | 0 | 7 | 36 | 29 | 36 | 80 | 86 |
| multi-2x4 | radar | none | 0.70 | 13 | 21 | 0 | 29 | 43 | 87 | 71 |
| multi-2x4 | mic | none | 0.50 | 0 | 36 | 93 | 50 | 14 | 40 | 64 |
| multi-2x4 | mic | none | 0.70 | 0 | 43 | 79 | 71 | 7 | 40 | 64 |
| multi-2x4 | mic-late | none | 0.50 | 0 | 36 | 64 | 7 | 0 | 33 | 50 |
| multi-2x4 | mic-late | none | 0.70 | 0 | 29 | 93 | 50 | 29 | 67 | 50 |
| multi-3x4 | radar | none | 0.50 | 0 | 7 | 36 | 29 | 36 | 80 | 86 |
| multi-3x4 | radar | none | 0.70 | 13 | 14 | 0 | 29 | 43 | 87 | 71 |
| multi-4x2 | radar | none | 0.50 | 0 | 0 | 29 | 29 | 36 | 100 | 86 |
| multi-4x2 | radar | none | 0.70 | 7 | 7 | 0 | 29 | 36 | 73 | 50 |

## 3. Full swings: the control sets of the options and the run of the join step

The options: the first 10 shots of `full-wedges` and of `full-driver`. The join step (`join-today`, `join-mix8`, `join-4400x7`) and the option `multi`: the first 50 shots of three sets. Half turn: the share of the shots whose ball turns more than 180 degrees in the shortest interval.

| Variant | Radar case | Set | Shots | Strict pass | Loose pass | Half turn |
| --- | --- | --- | --- | --- | --- | --- |
| reference | none | full-wedges | 10 / 10 | 9 / 9 | 10 / 10 | 0.0000 / 0.0000 |
| reference | none | full-driver | 10 / 10 | 10 / 10 | 10 / 10 | 0.0000 / 0.0000 |
| opt1-t3 | exact | full-wedges | 10 / 10 | 10 / 10 | 10 / 10 | 0.4000 / 0.4000 |
| opt1-t3 | exact | full-driver | 10 / 10 | 10 / 10 | 10 / 10 | 0.0000 / 0.0000 |
| opt1-t3 | err20 | full-wedges | 10 / 10 | 10 / 10 | 10 / 10 | 0.4000 / 0.4000 |
| opt1-t3 | err20 | full-driver | 10 / 10 | 10 / 10 | 10 / 10 | 0.0000 / 0.0000 |
| opt1-t3 | absent-slowest | full-wedges | 10 / 10 | 4 / 8 | 6 / 10 | 1.0000 / 1.0000 |
| opt1-t3 | absent-slowest | full-driver | 10 / 10 | 0 / 2 | 0 / 2 | 0.0000 / 0.0000 |
| opt1-t3x4 | exact | full-wedges | 10 / 10 | 10 / 10 | 10 / 10 | 0.4000 / 0.4000 |
| opt1-t3x4 | exact | full-driver | 10 / 10 | 10 / 10 | 10 / 10 | 0.0000 / 0.0000 |
| opt1-t3x4 | err20 | full-wedges | 10 / 10 | 10 / 10 | 10 / 10 | 0.4000 / 0.4000 |
| opt1-t3x4 | err20 | full-driver | 10 / 10 | 10 / 10 | 10 / 10 | 0.0000 / 0.0000 |
| opt1-t3x4 | absent-slowest | full-wedges | 10 / 10 | 3 / 5 | 4 / 8 | 1.0000 / 1.0000 |
| opt1-t3x4 | absent-slowest | full-driver | 10 / 10 | 0 / 0 | 0 / 2 | 0.2000 / 0.2000 |
| opt1-t4 | exact | full-wedges | 10 / 10 | 10 / 10 | 10 / 10 | 0.1000 / 0.1000 |
| opt1-t4 | exact | full-driver | 10 / 10 | 10 / 10 | 10 / 10 | 0.0000 / 0.0000 |
| opt1-t4 | err20 | full-wedges | 10 / 10 | 10 / 10 | 10 / 10 | 0.3000 / 0.3000 |
| opt1-t4 | err20 | full-driver | 10 / 10 | 10 / 10 | 10 / 10 | 0.0000 / 0.0000 |
| opt1-t4 | absent-slowest | full-wedges | 10 / 10 | 3 / 5 | 4 / 8 | 1.0000 / 1.0000 |
| opt1-t4 | absent-slowest | full-driver | 10 / 10 | 0 / 0 | 0 / 2 | 0.2000 / 0.2000 |
| opt2-mix10 | none | full-wedges | 10 / 10 | 10 / 10 | 10 / 10 | 0.0000 / 0.0000 |
| opt2-mix10 | none | full-driver | 10 / 10 | 8 / 10 | 10 / 10 | 0.0000 / 0.0000 |
| opt2-mix8 | none | full-wedges | 10 / 10 | 10 / 10 | 10 / 10 | 0.0000 / 0.0000 |
| opt2-mix8 | none | full-driver | 10 / 10 | 8 / 10 | 10 / 10 | 0.0000 / 0.0000 |
| opt3-always-p16 | none | full-wedges | 10 / 10 | 9 / 9 | 10 / 10 | 0.9000 / 0.9000 |
| opt3-always-p16 | none | full-driver | 10 / 10 | 9 / 10 | 10 / 10 | 0.0000 / 0.0000 |
| opt3-hybrid-p16 | exact | full-wedges | 10 / 10 | 9 / 10 | 10 / 10 | 0.4000 / 0.4000 |
| opt3-hybrid-p16 | exact | full-driver | 10 / 10 | 10 / 10 | 10 / 10 | 0.0000 / 0.0000 |
| opt3-hybrid-p16 | err20 | full-wedges | 10 / 10 | 9 / 10 | 10 / 10 | 0.4000 / 0.4000 |
| opt3-hybrid-p16 | err20 | full-driver | 10 / 10 | 10 / 10 | 10 / 10 | 0.0000 / 0.0000 |
| join-4400x7 | none | full-wedges | 50 / 50 | 50 / 50 | 50 / 50 | 1.0000 / 1.0000 |
| join-4400x7 | none | full-driver | 50 / 50 | 36 / 50 | 44 / 50 | 0.0000 / 0.0000 |
| join-4400x7 | none | full-irons | 50 / 50 | 49 / 50 | 50 / 50 | 0.2000 / 0.2000 |
| join-mix8 | none | full-wedges | 50 / 50 | 50 / 48 | 50 / 50 | 0.0000 / 0.0000 |
| join-mix8 | none | full-driver | 50 / 50 | 32 / 47 | 50 / 50 | 0.0000 / 0.0000 |
| join-mix8 | none | full-irons | 50 / 50 | 46 / 49 | 50 / 50 | 0.0000 / 0.0000 |
| join-today | none | full-wedges | 50 / 50 | 41 / 40 | 50 / 48 | 0.0000 / 0.0000 |
| join-today | none | full-driver | 50 / 50 | 50 / 50 | 50 / 50 | 0.0000 / 0.0000 |
| join-today | none | full-irons | 50 / 50 | 49 / 49 | 50 / 50 | 0.0000 / 0.0000 |
| multi-1x4 | none | full-wedges | 50 / 50 | 41 / 37 | 50 / 50 | 0.0000 / 0.0000 |
| multi-1x4 | none | full-driver | 50 / 50 | 50 / 50 | 50 / 50 | 0.0000 / 0.0000 |
| multi-1x4 | none | full-irons | 50 / 50 | 49 / 39 | 50 / 50 | 0.0000 / 0.0000 |
| multi-2x4 | none | full-wedges | 50 / 50 | 41 / 37 | 50 / 50 | 0.0000 / 0.0000 |
| multi-2x4 | none | full-driver | 50 / 50 | 50 / 50 | 50 / 50 | 0.0000 / 0.0000 |
| multi-2x4 | none | full-irons | 50 / 50 | 49 / 39 | 50 / 50 | 0.0000 / 0.0000 |
| multi-3x4 | none | full-wedges | 50 / 50 | 41 / 37 | 50 / 50 | 0.0000 / 0.0000 |
| multi-3x4 | none | full-driver | 50 / 50 | 50 / 50 | 50 / 50 | 0.0000 / 0.0000 |
| multi-3x4 | none | full-irons | 50 / 50 | 49 / 39 | 50 / 50 | 0.0000 / 0.0000 |
| multi-4x2 | none | full-wedges | 50 / 50 | 41 / 42 | 50 / 50 | 0.0000 / 0.0000 |
| multi-4x2 | none | full-driver | 50 / 50 | 50 / 50 | 50 / 50 | 0.0000 / 0.0000 |
| multi-4x2 | none | full-irons | 50 / 50 | 49 / 44 | 50 / 50 | 0.0000 / 0.0000 |

## 4. Chips: the step of the ball and the turn of the ball between two flashes

A calculation on the truth of the set (no image). Step: the movement of the ball in one interval, in ball diameters. Half turn: the share of the shots whose ball turns more than 180 degrees in the shortest interval of its pattern (min) and in one interval or more (any).

The table shows the rows at 0.50 m. The rows at 0.70 m have the same values, because the calculation uses only the truth of the set. The columns of the half turn use only the intervals inside one frame: for a variant with two frames, the interval from the last flash of frame 0 to the first flash of frame 1 is not in them. The study document (section 9.1) gives a separate calculation for that interval.

| Variant | Radar case | Step min (D) | Step max (D) | Half turn, min | Half turn, any |
| --- | --- | --- | --- | --- | --- |
| reference | none | 0.2123 | 1.348 | 0.0000 | 0.0000 |
| opt1-fix-2500x8 | none | 0.3032 | 1.926 | 0.0000 | 0.0000 |
| opt1-fix-4400x7 | none | 0.5337 | 3.39 | 0.0000 | 0.0000 |
| opt1-t3 | exact | 0.9097 | 2.827 | 0.0000 | 0.0000 |
| opt1-t3 | err10 | 0.9097 | 3.127 | 0.0000 | 0.0000 |
| opt1-t3 | err20 | 0.9097 | 3.188 | 0.0000 | 0.0000 |
| opt1-t3 | absent-slowest | 0.9097 | 5.779 | 0.2700 | 0.2700 |
| opt1-t3x4 | exact | 1.031 | 2.827 | 0.0000 | 0.0000 |
| opt1-t3x4 | err10 | 1.031 | 3.127 | 0.0000 | 0.0000 |
| opt1-t3x4 | err20 | 1.007 | 3.188 | 0.0000 | 0.0000 |
| opt1-t3x4 | absent-slowest | 1.031 | 6.549 | 0.4100 | 0.4100 |
| opt1-t4 | exact | 1.031 | 2.56 | 0.0000 | 0.0000 |
| opt1-t4 | err10 | 1.031 | 2.557 | 0.0000 | 0.0000 |
| opt1-t4 | err20 | 1.007 | 2.604 | 0.0000 | 0.0000 |
| opt2-geo10 | none | 0.4003 | 11.48 | 0.0000 | 0.7100 |
| opt2-geo8 | none | 0.3821 | 5.971 | 0.0000 | 0.2900 |
| opt2-mix10 | none | 0.3032 | 16.18 | 0.0000 | 0.8400 |
| opt2-mix8 | none | 0.3032 | 5.894 | 0.0000 | 0.2800 |
| opt3-always-p16 | none | 0.4852 | 3.082 | 0.0000 | 0.0000 |
| opt3-always-p20 | none | 0.4852 | 3.082 | 0.0000 | 0.0000 |
| opt3-hybrid-p16 | exact | 0.4852 | 2.57 | 0.0000 | 0.0000 |
| opt3-hybrid-p16 | err10 | 0.4852 | 2.399 | 0.0000 | 0.0000 |
| opt3-hybrid-p16 | err20 | 0.4852 | 2.843 | 0.0000 | 0.0000 |
| opt3-oneframe-8x4000 | none | 0.4852 | 3.082 | 0.0000 | 0.0000 |
| multi-1x4 | none | 0.2123 | 3.082 | 0.0000 | 0.0000 |
| multi-2x4 | none | 0.2123 | 3.082 | 0.0000 | 0.0000 |
| multi-3x4 | none | 0.2123 | 3.082 | 0.0000 | 0.0000 |
| multi-4x2 | none | 0.2123 | 4.623 | 0.0000 | 0.1000 |

## 5. The patterns: flashes, exposure and the range of docs/safety.md section 2.4

The row of a variant with a table contains each step and each fallback. The exposure is the minimum for the longest pattern (the rule of issue #222) and the step `2^n s` that the app sets. The ambient factor is the total exposure time against today.

For a variant with a table, the exposure columns are of its longest pattern, which can be a fallback. `opt3-hybrid-p16`: 30462 us and the step -5 are of its fallback `opt2-mix8`; its two-frame step needs 12212 us for each frame (the step -6). `opt1-t3`: 30462 us is of its fallback `opt2-mix8`; its longest step (5 x 7500 us) needs 30212 us, with the same step -5.

| Variant | Frames | Flashes (max) | Shortest interval (us) | First to last flash (us) | Exposure min (us) | Exposure step (log2 s) | Ambient factor | In the range of 2.4 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| reference | 1 | 8 | 1750 | 12250 | 12462 | -6 | 1.0000 | yes |
| opt1-fix-2500x8 | 1 | 8 | 2500 | 17500 | 17712 | -5 | 2.0000 | yes |
| opt1-fix-4400x7 | 1 | 7 | 4400 | 26400 | 26612 | -5 | 2.0000 | yes |
| opt1-t3 | 1 | 8 | 1750 | 30250 | 30462 | -5 | 2.0000 | yes |
| opt1-t3x4 | 1 | 8 | 1750 | 59500 | 59712 | -4 | 4.0000 | yes |
| opt1-t4 | 1 | 8 | 1750 | 59500 | 59712 | -4 | 4.0000 | yes |
| opt2-geo10 | 1 | 10 | 2000 | 60000 | 60212 | -4 | 4.0000 | no |
| opt2-geo8 | 1 | 8 | 2000 | 30500 | 30712 | -5 | 2.0000 | yes |
| opt2-mix10 | 1 | 10 | 1750 | 60000 | 60212 | -4 | 4.0000 | no |
| opt2-mix8 | 1 | 8 | 1750 | 30250 | 30462 | -5 | 2.0000 | yes |
| opt3-always-p16 | 2 | 8 | 4000 | 28000 | 12212\|12212 | -6\|-6 | 2.0000 | yes |
| opt3-always-p20 | 2 | 8 | 4000 | 32000 | 12212\|12212 | -6\|-6 | 2.0000 | yes |
| opt3-hybrid-p16 | 2 | 8 | 1750 | 30250 | 30462 | -5 | 2.0000 | yes |
| opt3-oneframe-8x4000 | 1 | 8 | 4000 | 28000 | 28212 | -5 | 2.0000 | yes |
| join-4400x7 | 1 | 7 | 4400 | 26400 | 26612 | -5 | 2.0000 | yes |
| join-mix8 | 1 | 8 | 1750 | 30250 | 30462 | -5 | 2.0000 | yes |
| join-today | 1 | 8 | 1750 | 12250 | 12462 | -6 | 1.0000 | yes |
| multi-1x4 | 2 | 12 | 1750 | 28000 | 12462\|12212 | -6\|-6 | 2.0000 | no |
| multi-2x4 | 3 | 16 | 1750 | 44000 | 12462\|12212\|12212 | -6\|-6\|-6 | 3.0000 | no |
| multi-3x4 | 4 | 20 | 1750 | 60000 | 12462\|12212\|12212\|12212 | -6\|-6\|-6\|-6 | 4.0000 | no |
| multi-4x2 | 5 | 16 | 1750 | 70000 | 12462\|6212\|6212\|6212\|6212 | -6\|-7\|-7\|-7\|-7 | 3.0000 | no |

## 6. Chips with another seed (folder `heldout`), start `radar`

The chips set made again with the seed 72102 (the set of the tables 1 to 5 has the seed 72101), with the same rules. The bands of ball speed have 14, 14, 15, 14, 14, 14 and 15 shots. The columns of the bands give the strict pass in percent.

| Variant | Start | Radar case | Strict pass of 100 | Loose pass of 100 | Slowest strict pass (m/s) | 5-9 m/s (%) | 9-13 m/s (%) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| reference | radar | none | 33 / 21 | 70 / 55 | 15.66 / 25.15 | 0 / 0 | 0 / 0 |
| opt2-mix8 | radar | none | 69 / 63 | 91 / 89 | 8.644 / 9.394 | 7 / 0 | 86 / 57 |
| opt1-fix-4400x7 | radar | none | 71 / 68 | 82 / 79 | 9.599 / 9.843 | 0 / 0 | 79 / 57 |
| opt1-t3x4 | radar | exact | 86 / 84 | 94 / 93 | 5.046 / 5.046 | 86 / 86 | 100 / 100 |
