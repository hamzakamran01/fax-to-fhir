# ADR 0029: A misread member ID is not another person

- Status: accepted
- Date: 2026-12-21
- Deciders: Hamza Kamran

## Context

Patient matching compared member IDs as equal or different. One misread character therefore counted the same as an ID of another person. With the name, birth date, sex, phone and postal code all equal, the score became 0.90, just under the limit of 0.92 for a confident match. On development documents that was the most common reason for a needless "possible duplicate", and on real handwriting only 41 percent of known patients were matched.

## Decision

A member ID within two character edits counts as a likely misreading and earns `1 - edits / length`, but only if the name and the birth date agree exactly. In every other case the comparison stays exact. The thresholds do not change.

The condition is there for twins. They share the birth date, address and phone, and on a family plan their IDs can differ in one digit. Only the given name tells them apart, so a near ID must not help when the given name differs.

## Consequences

| Measure                                          | Before | After |
| ------------------------------------------------ | ------ | ----- |
| Match recall, real handwriting, development (18) | 58.8%  | 88.2% |
| Match precision, same documents                  | 100%   | 100%  |
| Simulation, right matches of 3,600               | 2,944  | 3,103 |
| Simulation, wrong matches                        | 9      | 9     |
| Simulation, precision                            | 99.7%  | 99.7% |

- The simulation (`faxfhir-eval` matching, 180 synthetic people, 20 seeds) now also contains misread IDs and twins with neighbouring IDs.
- The smoke set does not change. The gain is where characters are misread.
- A patient whose insurance changed has a completely different ID and still goes to a person, on purpose.
- The rule was found on development documents. The next held-out run has to confirm it.

## Alternatives considered

- **Lower the limit from 0.92 to 0.90**: the same recall on these documents, but it also lets through pairs with a really different member ID.
- **Ignore the member ID when it differs**: throws away the one sign that tells two people with the same name and birth date apart.
