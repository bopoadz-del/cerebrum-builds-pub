# Formulas: concrete pours
File 3 of 3. This file holds the calculations. The limits and defaults come from File 2. File 1 says when to use each one.
## Rules for every calculation
- Compare the exact figure with the limit first, and round only for display. Use decimal arithmetic, so that 45.7 - 25.7 is exactly 20.0.
- A figure exactly on a limit passes.
- A missing input is asked for by name. It is never taken as zero.
- An input outside its accepted range is refused, and the message says why.
- Every result shows its inputs, its formula, its unit and any default used.
## How the results feed each other
| Result | Goes into |
|---|---|
| Formula 1, planned volume | Formula 2 |
| Formula 3, early strength | Formula 4, strength at striking |
mula 1, planned volume | Formula 2 |
| Formula 3, early strength | Formula 4, strength at striking |
| Formula 5, strength of each cylinder | Formula 6, average of the test |
| Formula 6, not accepted | a non-conformance record |
| Formula 2, major difference | a non-conformance record |
## Formula 1: concrete volume
```
Rectangular:  V1 = L x W x T
Cylinder:     V1 = pi x (D / 2)^2 x H
Net volume    = V1 x n
Order volume  = Net volume x (1 + w / 100)
```
L, W and T are length, width and thickness in m. D and H are diameter and height in m. n is the number of elements, and w is the waste in percent.
- The dimensions of the chosen shape are all required and above 0.
- Waste is never assumed. With none given, show the net volume and say that the waste is not given.
- Waste is never assumed. With none given, show the net volume and say that the waste is not given.
- Waste is typed as 5 for 5 percent. A figure above 0 and below 1 is refused as a likely typing mistake.
- The number of elements is 1 when not given.
- Round to 3 decimals.
**Examples:**
- Wall 12 x 0.4 x 3.5 m, one element, waste 5: net 16.8 m3, order 17.64 m3.
- Column 0.6 m diameter, 4 m high, six elements, no waste given: net 6.786 m3.
## Formula 2: volume poured against planned
```
Difference          = net planned volume - volume poured
Difference, percent = difference / net planned volume x 100
```
A negative figure means more was poured than planned. Grade the size of the percentage with the table in File 2.
**Examples:**
- Planned 16.8, poured 16.2: 0.6 m3, 3.6%, minor.
percentage with the table in File 2.
**Examples:**
- Planned 16.8, poured 16.2: 0.6 m3, 3.6%, minor.
- Planned 16.8, poured 15.0: 1.8 m3, 10.7%, major.
## Formula 3: early strength from temperatures
```
MI  = sum of [ max(0, Ti - T0) x dti ]
te  = MI / (Tref - T0) / 24
R   = te / (a + b x te), never above 1
f   = f28 x R
```
Ti is a recorded temperature in degC and dti is the hours it stands for. T0 is the datum temperature and Tref is the reference temperature. MI is the maturity index in degC.h. te is the equivalent age in days. a and b are the strength-gain constants. R is the share of the 28-day strength. f28 is the cylinder strength of the grade, and f is the early strength in N/mm2.
- Each temperature has its own number of hours, above 0. Lists of different length are refused.
mm2.
- Each temperature has its own number of hours, above 0. Lists of different length are refused.
- A temperature below the datum adds nothing. It is not counted as negative.
- Accepted temperatures: -30 to 100 degC.
- Round the strength to 1 decimal for display.
**Examples, all with the defaults in File 2:**
| Temperatures, degC | Hours | Grade | MI | te, days | R | f, N/mm2 |
|---|---|---|---|---|---|---|
| 28, 34, 31 | 12, 12, 12 | C30/37 | 1476 | 2.050 | 35.7% | 10.7 |
| 18 | 12 | C30/37 | 336 | 0.467 | 10.6% | 3.2 |
| 25, 30, 28 | 12, 12, 12 | C40/50 | 1356 | 1.883 | 33.6% | 13.5 |
## Formula 4: when wall formwork may be struck
```
Floor = 12 h, or 8 h only with the Engineer's special approval
H     = the largest of: Floor, the proposed time, the project's own longer time
```
special approval
H     = the largest of: Floor, the proposed time, the project's own longer time
```
Then the strength check:
| Strength at striking, fc | Result |
|---|---|
| fc is at least fs and at least fd | strength met; strike at H |
| fc is below fs or below fd | formwork stays, for at least H and until a new result passes |
| no fc, or no fd | H is a time only; say "strength not proven" |
H is the striking time in hours, counted from the finish of the pour. fs is the least surface strength. fd is the strength the designer requires at striking. fc is a real result, or the early strength from Formula 3.
- A strength never lowers H, however high it is.
- A proposed time below the floor is raised to the floor, and the answer says so.
owever high it is.
- A proposed time below the floor is raised to the floor, and the answer says so.
- The approval needs a reference. Without one, the floor is 12 h.
- The answer names each check that failed.
**Examples:**
| Proposed | Approval | Project time | fc | fd | Answer |
|---|---|---|---|---|---|
| 36 h | no | none | 10.7 | 5 | 36 h, strength met |
| 10 h | no | none | 10.7 | 5 | 12 h, strength met, time not lowered |
| 12 h | no | none | 3.2 | 5 | formwork stays, at least 12 h and until a result reaches 5 |
| 8 h | yes | none | 7 | 5 | 8 h, strength met |
| 6 h | yes | none | 7 | 5 | 8 h, strength met |
| 12 h | no | 24 h | 7 | 5 | 24 h, strength met |
| 8 h | no | none | none | 5 | 12 h, strength not proven |
## Formula 5: strength of one cylinder
```
A = (pi / 4) x d^2
none | 5 | 12 h, strength not proven |
## Formula 5: strength of one cylinder
```
A = (pi / 4) x d^2
f = P x 1000 / A
```
P is the failure load in kN. d is the diameter in mm. A is the area in mm2 and f is the strength in N/mm2.
- The diameter is 150 mm when not given, and the answer says so.
- Accepted diameters: 100 to 300 mm.
- This is for cylinders only. No cube or core conversion is made.
**Examples:**
- 560 kN on 150 mm: 31.69 N/mm2.
- 548 kN on 150 mm: 31.01 N/mm2.
- 250 kN on 100 mm: 31.83 N/mm2.
## Formula 6: 28-day acceptance
```
One strength test = average of its cylinders
Check 1: average of every three tests in a row >= fck
Check 2: every single test >= fck - 3.5     when fck is 35 or less
every single test >= 0.90 x fck    when fck is above 35
Accepted = both checks pass
```
s 35 or less
every single test >= 0.90 x fck    when fck is above 35
Accepted = both checks pass
```
fck is the cylinder strength of the grade in N/mm2. The number of cylinders in one test is in File 2.
- With fewer than three tests, check 2 still runs. The result is "not enough tests yet", or "not accepted" if check 2 fails.
- Tests are taken in the order of their sampling dates, for one grade.
**Examples:**
| Grade | Three tests in a row | Average | Lowest allowed single test | Result |
|---|---|---|---|---|
| C30/37 | 31.4, 27.9, 32.6 | 30.63 | 26.5 | accepted |
| C30/37 | 31.4, 26.2, 33.0 | 30.20 | 26.5 | not accepted: 26.2 is too low |
| C30/37 | 30.5, 29.0, 29.6 | 29.70 | 26.5 | not accepted: the average is too low |
| C40/50 | 46.0, 37.5, 39.0 | 40.83 | 36.0 | accepted |
6.5 | not accepted: the average is too low |
| C40/50 | 46.0, 37.5, 39.0 | 40.83 | 36.0 | accepted |
Two cylinders of 31.69 and 31.01 make one test of 31.35 N/mm2.
## Formula 7: mass concrete temperature check
```
Difference = core temperature - surface temperature
Risk of cracking = yes when core > 70 or difference > 20
```
**Examples:**
- Core 66, surface 48: difference 18, no risk.
- Core 68, surface 45: difference 23, risk, because the difference is too large.
- Core 45.7, surface 25.7: difference 20.0, exactly on the limit, no risk.
## Formula 8: curing time to reach a share of the strength
```
t = a x R / (1 - b x R)
```
t is the days of standard moist curing. R is the share wanted, such as 0.70. a and b are in File 2.
- R is above 0 and not above 1.
curing. R is the share wanted, such as 0.70. a and b are in File 2.
- R is above 0 and not above 1.
- Refuse when 1 - b x R is 0 or less: that share is never reached.
**Example:** R 0.70 with the defaults gives 6.91 days.

