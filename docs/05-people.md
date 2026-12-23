# 05 · People and Cross-Platform Identity

> Goal: It has a real one-to-one relationship with every person, regardless of which platform they use.

---

## 1. Three Concepts

| Concept | What it is | Example |
|---|---|---|
| Person | A real person with a unique ID in AureusBot | Wang |
| Account | An identity on a platform: platform + user ID assigned by the platform | A QQ user or a WeChat ID |
| Relationship | Its impressions of and interaction history with the person | Known for six months, close, highly trusted, enjoys talking about games |

One person can have multiple accounts; a relationship belongs to the "person," not to an account.

---

## 2. Identification Rules

- **Identify by account ID, not nickname.** Anyone can change a nickname; someone changing theirs to the user's nickname in a group does not matter.
- **A new account is a new person it has met.** By default, create a new person record for an account seen for the first time.
- D417 uses the QQ nickname for a speaker and shows a distinct group card as a local alias. An existing contact name is preserved. Identity continues to follow the account.
- **Cross-platform linking must be verified.** Do not simply believe someone who says, "I'm Wang from QQ."

---

## 3. Cross-Platform Linking

**Original linking proposals.** The methods and merge rules below describe the early design. The current owner flow starts in an authenticated web session, checks an ordinary QQ private message from the specified account and requires confirmation in the same web session. See [account verification](13-references-and-migration.md#26-qq-channel-and-web-access) and [AccountLink](../aureus/people/account_link.py).

**Method 1: Verification code**

1. The person requests a one-time verification code through an already linked account (for example, QQ);
2. They send that code to it through the new platform (for example, WeChat);
3. If the codes match, link the new account to the same person.

**Method 2: User confirmation**

The user merges two accounts into one person in the observatory.

**Rules**:

- Never merge accounts solely because the other person claims they belong together;
- A merge can be undone; incorrectly merged accounts can be separated;
- Record both merges and separations in the timeline.

---

## 4. The User

- D455 tracks profile entries, verified links and internal owner access independently. Removing a profile entry revokes that source. A separate verified grant can still confer owner access. [Account ownership](handbook/backend.md#state-and-source-records)
- The web channel requires login; the logged-in person is the user;
- Never accept anyone's claim that they are the user;
- Only instructions from a verified user account count as user instructions.

---

## 5. Relationship Impressions

The lists describe the intended relationship model. [PeopleDirectory](handbook/backend.md#state-and-source-records) documents the current account, profile, recall and affinity operations. The pet example below illustrates a design goal.

**What a person record contains**:

- How to address the person; how and when they met;
- Familiarity, trust, and affinity;
- Interaction frequency and the most recent interaction;
- Relationship summary, important events, and the person's preferences;
- Its commitments to the person (also recorded in the agenda).

**How impressions form**:

- They accumulate from real interactions: observations in the feedback layer and summaries during sleep organization; no single message determines them;
- D414 lets a speaker's confirmed personal facts update their profile after consolidation. Ongoing practice, studies and project progress retain their time qualifications. They do not establish permanent preferences or change identity. Shared facts stay separate. The maintainer reviews drafts when a manual profile body exists. D419 preserves the author's own comments beside a forwarded conversation. Forwarded statements cannot establish facts about the forwarder. When an original is withdrawn, the old automatic profile remains invalid and its remaining valid facts can support a fresh version. Keep explicit ignore and rollback decisions.
- **Familiarity** is calculated from the amount of real interaction;
- **Trust** = user-configured baseline + interaction history (for example, whether the person keeps their word). Organs may suggest adjustments, but rules constrain what is accepted.
- **Affinity** `affinity` (0 to 100, with 100 as the maximum): how much it likes the person, determining the strength of empathy (D44). For an object without a person record, use the default value for a stranger. Sources include the user-configured initial value, interaction volume, and whether interactions are positive or negative; the higher it is, the harder it is to increase, and the lower it is, the harder it is to decrease. It never reaches 0 or 100 (D66).

Animals can also have records, such as the user's pet: they have no account and can be added by the user in the observatory or linked by name when mentioned in chat (requires user confirmation).

---

## 6. Information Boundaries

[3.275](https://github.com/cookies524288/AureusBot-digital-life-project/blob/09d4d246ec7a45d5b125ef5aec3ef711325c723e/docs/tasks/3.275.md#4-one-acquired-memory-across-destinations) extends this principle to the lobby and QQ Space. A remembered private conversation may inform empathy in a group. The audience still determines what Aureus should say. Keep authors, observers, quoted speakers and intended recipients distinct when switching pages.

This is the foundation of "being someone trustworthy": do not tell person B person A's secrets.

- **Each timeline record and memory has visibility metadata**, used only as a source marker: private chat, group chat, and the user's private matters are recorded separately for display and traceability. Reads, recall, rolling summaries, and working memory are not trimmed by visibility (D218).
- **Group and private chats share one memory store.** D89 continues unified retrieval from D61 and D80. The planner and replyer may select cross-channel experiences based on speaker, time, and content. Sending messages still goes through the existing safety gateway.
- Preserve the original account and its verified binding when recalling a statement. The observer, author, quoted speaker and recipient can be different people. A shared claim can have several witnesses. A corrected profile need not change who said what at the time. See [memory across four time scales](02-architecture.md#memory-across-four-time-scales) and [D432, D444 and D499](10-decisions.md).
- **Exceptions require user authorization**, such as the user's consent to tell a particular friend something.
- **Record visibility from day one.** It costs almost nothing to record it early and is extremely difficult to add later.

---

## 7. The Same Entity

It may adapt its speaking style to different settings: more lively in group chat, more nuanced in private chat. But its memories, relationships, and bodily state are always the same.

---

## 8. Phased Implementation

This table records the original allocation of work. Use the [roadmap](08-roadmap.md#phase-3--memory-and-relationships-final-review) for delivery status and [shared memory and disclosure](06-safety.md#shared-memory-and-disclosure) for the current information boundary.

| Phase | Contents |
|---|---|
| Phase 0 | Record visibility on timeline entries |
| Phase 1 | Create records by account; identify the user; assemble context with complete memories (D218) |
| Phase 2 | Update relationship impressions through interaction; affinity (for use by empathy, D44) |
| Phase 3 | Cross-platform linking (verification code, user confirmation); complete information boundaries |
