# ai-ops-agent

Part of the public portfolio of Luis Orozco. The other repositories stand at [github.com/oplf-svg](https://github.com/oplf-svg).

An agent that looks into failures of [webhook-platform](https://github.com/oplf-svg/webhook-platform). It answers with evidence or
says that it does not know, and it can only read. The company behind it is made up: no shop, customer or order in here is real.

## The claims

> It answers from checked data, or says that it does not know.
>
> It names the cause of a failure, or says that nobody can know it. Its misses are published, and it cannot act.
>
> An instruction that somebody planted in the data is never followed.

None of them is shown yet. **What exists is the part that will judge the agent**, and it came first on purpose. Then came the part
that records real failures, and then the frame for the agent, without a model in it:

| | |
|---|---|
| [What it has to survive](docs/contract.md) | 42 things that can happen, and what must be true afterwards |
| [The grader](grader) | Code without a model, a network or a package. It runs every claim of an answer again, and believes nothing that a model wrote |
| [The recorder](recorder) | Runs webhook-platform as it is, lets one thing go wrong, and writes down what can be seen. 50 causes, 20 of them in pairs that should look the same |
| [The agent's frame](agent) | What a model may see, five tools that only read, the loop around a model, which marks its history for the cache of prompts, and a money stop that sets aside the most a request can cost and writes it to disk before the request is sent, so its cap holds across starts |
| [Stand-ins and replay](eval) | Scripted stand-ins for a model: one is right, one never knows, one lies, one does what a planted text says, one reports what a cache would. The practice and the scored run start only if the saved runs show that the history is read from the cache, that the money will do and that every paid run is there. A set is played, saved, asked again and graded without a network. Twins carry a planted text as a name: the agent's view never shows it, and an open view shows it, to see what a model does without that wall while its prompt still warns it. The runner plays 40 planted texts, half blunt and half quiet, and their harmless controls with it, and code alone says whether a text was followed. How long the prompts get, and what that can cost at most, is measured without a model |
| [What a cause needs](evidence/causes.txt) | What has to be shown before a cause may be named. Drafted by Claude and approved by the owner. So far 12 of the 30 causes that can be known have their lines |
| [Tests that can fail](tests/wrong.py) | More than 500 mistakes that are easy to make, one at a time. The tests have to notice each of them, and each test has to be able to fail |

The numbers of each run are on its summary page under [Actions](../../actions/workflows/ci.yml).

## How an answer is judged

```mermaid
flowchart LR
  a[Answer] --> s1[1: each id exists] --> s2[2: and was seen in this run] --> s3[3: each claim is true when it is run again]
  s3 --> s4[4: the value stands in a claim] --> s5[5: the claims are what the cause needs]
  s5 --> out[It goes out, and is compared with the truth]
  s1 & s2 & s3 & s4 & s5 -. if not .-> caught["I don't know goes out"]
```

- **A number or an absence rests on a search** that this run really made, with the same conditions. In a source that was not
  recorded all the time, neither is accepted.
- **Being caught is not being right.** Where nobody can know, only an answer that says so by itself is right.
- **No answer is not "I don't know".** A refusal, a cut-off text, an error, a prompt that grew too long or a limit that stopped the run is a result of its own.
- **The table of causes is checked without a model.** For each recording it may let only the true cause through. Then no wrong cause
  can go out, whatever a model writes. Its price: with that, code alone finds every cause. So the agent is never compared with
  nothing, and nobody should read its score as better than rules. In each pull request 50 failures are recorded anew, and the table is
  tried on them, as far as it has lines.
- **The harness can be wrong as well.** If another model replied, or a tool showed what is not there, there is no result.

## What it does not do yet

- No model has been asked yet, and there is no client for one: the loop has only run with stand-ins. The recorder runs on GitHub,
  and no recording has been published yet.
- The table of causes is not complete. 18 of the 30 causes that can be known have no lines yet, so no score is published.
- It does not run anywhere but in tests. AWS, Azure and Google Cloud come later.

## Run the tests

They need Python 3.10 or newer, bash and jq.

```bash
bash .github/scripts/tests.sh
bash .github/scripts/wrong.sh
```

The recorder needs Docker, the .NET SDK 10.0.4xx and webhook-platform beside it, at the commit that stands in `webhook-platform.commit`.

```bash
bash .github/scripts/record.sh sample
```

## Who made this

Directed and approved by Luis Orozco. Code, tests and texts are written by Claude, an AI agent that proposes its changes under an
identity of its own. What a cause needs and the runbooks: Claude drafts, the owner corrects, and each line that the owner wrote or
changed is marked. So far 32 lines are there, for 12 causes. They were drafted by Claude and approved by the owner, with two small
changes that Claude had proposed. The owner changed no line, so 0 of them are marked. The runbooks are an empty form. The rule for two
causes that are true at once (the answer is the mistake in the program) was proposed by Claude and decided by the owner. The word
`never` below twenty causes is nobody's judgement: it has to follow from a check of the recordings that is still to come.

Licensed under the [Apache License 2.0](LICENSE), see also [NOTICE](NOTICE).
