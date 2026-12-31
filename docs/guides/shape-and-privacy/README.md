# Data shape and privacy: user guide

Status: current

How to keep, copy, measure and protect the statistical shape of your data with
the `decoy` CLI. "Shape" means things like how many customers are in each
state, or how order amounts are spread out.

The commands on these pages run on the sample file below. Outputs are shortened.

## Pick the page for your task

| I want to... | Read |
|---|---|
| Understand which tool fits my problem | [1. Choose your approach](01-choose-your-approach.md) |
| Mask a real file and check what shape survived | [2. Check shape after masking](02-check-shape-after-masking.md) |
| Make fake data that looks like my real data | [3. Fit and generate](03-fit-and-generate.md) |
| Learn about differential privacy fits | [4. Differential privacy](04-differential-privacy.md) |
| Understand a score, a grade or a verdict | [5. Reading fidelity reports](05-reading-fidelity-reports.md) |
| Fix an error or a surprising result | [6. Troubleshooting](06-troubleshooting.md) |

## The four ideas, in one minute

- **Masking** changes sensitive values in a real file, row by row. You still
  have one output row per real row. It has no formal privacy proof.
- **Fitting** (`decoy fit`) reads a real file and writes a small JSON summary
  of each column, called a snapshot.
- **Statistical generation** builds brand-new rows by sampling from a snapshot.
- **Fidelity** is a score from 0 to 1 that says how close the output's shape
  is to the source's shape. It is a measurement. It is not a privacy property.

Differential privacy (DP) is an optional mode of fitting. It adds calibrated
noise to the summary.

For a certified release, epsilon and delta bound how much adding or removing one row
can change the probabilities of released results. The budget covers the released
single-column summaries together. A person can contribute more than one row.

This CLI has no certified install for DP fitting.

## Sample data used on these pages

Start in a new, empty directory. Save the script as `make_customers.py` and run
`python make_customers.py`. It creates 500 made-up customer rows. Run the
remaining commands from this directory.

```python
import csv
import random

rng = random.Random(7)
states = ["CA"] * 216 + ["TX"] * 117 + ["NY"] * 99 + ["FL"] * 45 + ["WA"] * 23
rng.shuffle(states)
# weights for gold, silver, bronze: no Florida customer is gold
tiers = {"CA": (5, 3, 2), "TX": (2, 5, 3), "NY": (3, 3, 4), "FL": (0, 4, 6), "WA": (4, 4, 2)}
first = ["Ana", "Ben", "Cara", "Dan", "Eve", "Finn", "Gia", "Hal", "Ivy", "Jon"]
last = ["Lee", "Diaz", "Khan", "Moss", "Nguyen", "Ortiz", "Park", "Reed"]

with open("customers.csv", "x", newline="") as out:
    rows = csv.writer(out)
    rows.writerow(
        ["customer_id", "full_name", "email", "state", "tier", "amount", "signup_date", "is_active"]
    )
    for number, state in enumerate(states, start=1):
        a, b = rng.choice(first), rng.choice(last)
        rows.writerow(
            [
                number,
                f"{a} {b}",
                f"{a}.{b}{number}@example.com".lower(),
                state,
                rng.choices(["gold", "silver", "bronze"], tiers[state])[0],
                f"{min(5 + rng.expovariate(1 / 40), 500):.2f}",
                f"{rng.choice([2021, 2022, 2023])}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}",
                rng.random() < 0.8,
            ]
        )
```

```text
customer_id,full_name,email,state,tier,amount,signup_date,is_active
1,Ivy Reed,ivy.reed1@example.com,CA,silver,8.75,2021-12-06,True
2,Ben Nguyen,ben.nguyen2@example.com,TX,bronze,45.25,2022-02-20,False
```

`state` has five values (CA 216, TX 117, NY 99, FL 45, WA 23). `tier` depends
on `state`. `amount` is skewed toward small values.

## Limits to know before you start

- `decoy fit` keeps no values for a column it treats as sensitive. That includes
  a column whose values are nearly all different, such as order amounts. To copy
  the shape of such a column you pass `--include-values`, and the snapshot then
  holds real data. See [page 3](03-fit-and-generate.md#step-1-fit-a-snapshot).
- A date column keeps its mix of years. Months and weekdays are not copied. A raw
  date summary stores date bounds and year counts, plus exact counts for declared
  placeholder dates. A default fit can merge sparse years into ranges.
- The fidelity report compares one column at a time, and it can give a good
  score to output that is wrong. See
  [page 5](05-reading-fidelity-reports.md#what-the-report-misses).
- `condition_on` keeps the 25 most common pairs of values unless you raise the
  cap.
- This CLI has no certified install for DP fitting. See
  [page 4](04-differential-privacy.md#before-you-start-the-certified-environment).

## Related reference

- Command reference: [`docs/cli-reference.md`](../../cli-reference.md)
  (`decoy fit`, `decoy run`, `decoy report fidelity`).
- In the terminal: `decoy explain differential-privacy`, `decoy explain keys`.
- How it works inside the engine: the distribution-integrity developer docs in
  the `decoy-engine` repo, `docs/distribution-integrity/`.
- What Decoy does not prove: `docs/what-we-cannot-prove.md` in `decoy-engine`.
