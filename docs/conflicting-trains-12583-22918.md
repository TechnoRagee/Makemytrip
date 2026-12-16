# Conflicting records: trains 12583 and 22918

Status: investigated, **nothing corrected**. No record was deleted, merged or rewritten.

For both numbers, `rail_route` holds two stop lists for two different routes, while `rail_time` has one row.
In both cases one stop list agrees with `rail_time`, and the other is an exact copy of a different train that
is also stored under its own number. The likely cause is that the copy was imported under the wrong number.

## Train 12583

| | Stop list A | Stop list B |
|---|---|---|
| `rail_route` ids | 3049-3053 (5 stops) | 2721-2726 (6 stops) |
| `train_type` | Double Decker Trains | Sampark Kranti Trains |
| Route | Lucknow NE 04:55 - Bareilly - Moradabad - Ghaziabad - Anand Vihar 12:55 | New Delhi 22:35 - Ghaziabad - Kanpur - Allahabad - Gyanpur Road - Manduadih 11:10 |
| Agrees with `rail_time` id 282 (ANVT DOUBLE DKR, 04:55-12:55, Fri and Sun) | **Yes**: ends, times and type | No |
| Also stored as | no other train | **12582** (NDLS MUV SF EXP), ids 2715-2720: all 6 stops and times identical |

Supporting: the return train 12584 is Anand Vihar - Lucknow NE, also a double decker. The ids of list B follow
directly after those of 12582 (2715-2720, then 2721-2726).

**Conclusion:** list A belongs to 12583. List B is 12582's.

## Train 22918

| | Stop list A | Stop list B |
|---|---|---|
| `rail_route` ids | 55569-55594 (26 stops) | 3796-3808 (13 stops) |
| `train_type` | Mail/Express/Superfast | Humsafar Trains |
| Route | Haridwar 18:30 - Meerut - H Nizamuddin - Kota - Vadodara - Surat - Bandra Terminus 22:00 (day 2) | Jammu Tawi 07:25 - Ambala - Lucknow - Varanasi - Gaya - Dhanbad - Sealdah 18:05 (day 2) |
| Agrees with `rail_time` id 2387 (HW BDTS SF EXP, 18:30-22:00, Thu) | **Yes**: ends, times and type | No |
| Also stored as | no other train | **22318** (HUMSAFAR SF), ids 3741-3753: all 13 stops and times identical |

Supporting: the return train 22917 is Bandra Terminus - Haridwar.

**Conclusion:** list A belongs to 22918. List B is 22318's.

## What visitors see now

- The train pages show list A first. List B follows as "Another Timetable Recorded", with running days not
  recorded. The two lists are never combined into one journey.
- A search from New Delhi to Manduadih still lists 12583 next to 12582, and Jammu Tawi to Sealdah lists 22918
  next to 22318, because the stored records say so. This ends once list B is corrected.

## Evidence still needed

The database is consistent with itself, but it is the only source checked. Before correcting it, confirm with
Indian Railways (NTES or the current Trains at a Glance):

1. 12583 runs Lucknow - Anand Vihar only, and 12582 is New Delhi - Manduadih (now Banaras).
2. 22918 runs Haridwar - Bandra Terminus only, and 22318 is Jammu Tawi - Sealdah.

## Proposed correction (not run)

If confirmed, removing list B loses no information, because it remains under its own number. Keep a backup of
the rows, run it in a transaction, check that 6 and 13 rows are affected, then clear the railway cache with
`python backend/scripts/clear_cache.py trains`.

```sql
-- 6 rows, the copy of 12582
DELETE FROM rail_route WHERE trainno = '12583' AND train_type = 'Sampark Kranti Trains' AND id BETWEEN 2721 AND 2726;
-- 13 rows, the copy of 22318
DELETE FROM rail_route WHERE trainno = '22918' AND train_type = 'Humsafar Trains' AND id BETWEEN 3796 AND 3808;
```

## Reproducing the comparison

```sql
SELECT x.trainno, COUNT(*) AS identical_stops
FROM rail_route m
JOIN rail_route x ON x.stationcode = m.stationcode AND x.arrivaltime = m.arrivaltime
                 AND x.departuretime = m.departuretime AND x.trainno <> m.trainno
WHERE m.trainno = '12583' AND m.train_type = 'Sampark Kranti Trains'   -- or '22918' / 'Humsafar Trains'
GROUP BY x.trainno ORDER BY identical_stops DESC;
```
