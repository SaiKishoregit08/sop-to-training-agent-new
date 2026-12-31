# PowerPoint presenter narration verification

## Where the short scripts came from

The original writing plan suggested 53 words for a synthetic three-row technical table. Luna produced 72 words, estimated at 34 seconds, and passed both checks. The budget was based mostly on the number of facts, and the delivery review focused on fluency and readback without explicitly testing how well the script explained relationships. The model request had no application-set output token cap.

The saved Dispatch reference sheet run fell back after three delivery rejections. The extracted text and teaching-plan evidence included `Dispatch Register`, and all three saved drafts retained that name. The original user upload and its failed attempts were unavailable. A controlled replay on the same synthetic slide reproduced a missing term by replacing `Dispatch Register` with “the register” in the first draft. The source text and plan still contained the term. Local accuracy validation caught the omission in the generated wording and sent the exact name, fact ID, and source instruction to the retry.

## Implementation

- The writer and the accuracy gate use the same fact-linked exact terms from extracted text, table rows, notes, and supplied visual descriptions. The accuracy gate checks that the required name appears in the script and in the passages cited for that fact. Its independent semantic review checks other source-specific names and binds controls, values, units, conditions, exclusions, roles, and timing to their source actions.
- Pacing comes from the evidence and teaching structure. The presenter prompt aims for roughly 60–90 seconds when the material supports it. Short definitions can finish in a few sentences. Dense explanations can run longer. The delivery reviewer uses the slide's source facts, structure, and purpose to look for weak connections, superficial readback, and repetition. Duration is guidance.
- Retries identify the affected passages and evidence and retain an earlier source-accurate draft as a reference when a later attempt loses meaning. Each rewritten or manually edited script must pass the full accuracy and delivery checks before it can receive an audio review receipt. Single-slide drafting still allows up to three attempts. Deck writing allows up to two.
- Exhausted runs retain an editable draft. A source-accurate draft that needs delivery work appears as **AI Draft — Human Review Required**. A draft without confirmed source accuracy appears as **Unverified AI Draft**. PowerPoint opens in AI mode. Source Readback is a separate selection.
- PowerPoint audio requests specify the selected narration mode and confirm user review. AI audio requires a receipt for every spoken slide, tied to the exact script and source. Kokoro uses the existing synthesis path.

## Live Luna results

These examples use synthetic slides. Estimates are based on the spoken script, and model results can vary on another run.

| Case | Observed result |
| --- | --- |
| Three-row specifications table | Before the change, 72 words and about 34 seconds. After the change, 85 words and about 40 seconds. Two delivery rejections identified a long sentence, generic table framing, and a repeated closing. Attempt three passed both gates and connected each limit with the appropriate failure response. |
| Dense calibration sequence, limits, notes, and release approval | 127 words and about 59 seconds. An added release prerequisite failed accuracy. A second draft failed to establish order in the cited passages. Attempt three preserved the check order, all three limits and responses, the Calibration Log duties, and the release approval rule. Both gates passed. |
| Sparse dispatch terminology | 38 words and about 18 seconds. The first draft repeated the definition. Attempt two explained the interval and the purpose of the exception log in two sentences and passed both gates. |
| Controlled omission of Dispatch Register | The first draft was rejected locally for omitting the exact record name. Luna restored it in attempt two and preserved the handoff timing and record fields. Both gates passed. |
| Exhausted retry | In a separate live replay, the final accurate candidate still repeated that the parcel ID and timestamp go in the same entry. After three attempts the script remained editable with source accuracy passed, delivery failed, and no audio receipt. Automated tests also exercised three attempts that never restored a required technical term. That draft remained unverified. |

The final live model calls completed with `finish_reason: stop`. Writer responses reached 985 completion tokens, including the teaching plan and any reasoning tokens. The adapter now reports an explicit provider length stop if it occurs. PowerPoint-only accuracy in these examples was grounded against the uploaded file.

## Approval verification

Using the sparse live-verified script, the real Kokoro endpoint returned HTTP 422 with no user approval, no receipt, or changed script text. It returned HTTP 200 with the exact approved script and generated a 15.979-second track. The backend tests also verified that a mixed deck of AI-verified and local scripts is rejected in AI mode, invalid edits cannot obtain a receipt, and explicitly selected readback can still produce reviewed audio.

Verification passed 149 focused backend tests and seven React voice browser tests. The frontend build and `git diff --check` passed.
