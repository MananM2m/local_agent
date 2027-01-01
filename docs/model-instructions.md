# Model instructions

mananbot supplies prompts to its local models at each stage of a task. The source links below show the current wording and where each prompt runs.

## Programming and tool use

| Instruction | Job |
| --- | --- |
| [Base worker prompt](../mananbot/agent.py#L82) | Sets the worker's role, treats file and tool content as untrusted data, and requires claims about tools to match their results. |
| [Tool and scope instructions](../mananbot/agent.py#L83) | Lists the worker's JSON actions, limits it to the assigned subtask, and explains when to inspect, edit, verify, and finish. |
| [Programming guidance](../mananbot/agent.py#L331) | Directs the worker to inspect the implementation and tests, preserve behavior outside the requested change, and run the smallest relevant check. |
| [Security review guidance](../mananbot/agent.py#L333) | Directs the worker to report the location, impact, and remediation for findings. The following sentence is the locally edited model instruction about exploits, access, and device protections. |
| [Maintenance guidance](../mananbot/agent.py#L251) | Explains mananbot's settings, source inspection, and when changes take effect. |
| [Architect clarification prompt](../mananbot/routing.py#L113), [request-input handler](../mananbot/agent.py#L269), and [specialist response loop](../mananbot/flow.py#L292) | The architect can pause planning for essential missing details; workers can pause their assigned job. Answers return to the requesting stage. |
| [Desktop actions](../mananbot/desktop.py#L17) and [USB device actions](../mananbot/devices.py#L27) | Describe the actions and arguments the worker can request when the workflow has access to those tools. |

The worker prompt guides model behavior. Runtime approval checks live in [`Manager.consent()`](../mananbot/agent.py#L258) and [`Manager.tool()`](../mananbot/agent.py#L497), with a separate [desktop approval request](../mananbot/flow.py#L260).

## Routing and review

| Instruction | Job |
| --- | --- |
| [Shared supervisor rules](../mananbot/routing.py#L92) | Limits supervisors to dispatch and review, treats supplied content as evidence, and requests structured decisions. |
| [Router](../mananbot/routing.py#L93) | Classifies the request, flags programming work, and estimates depth, reasoning, and output length for escalation. |
| [Senior planner](../mananbot/routing.py#L105) | Breaks a task into ordered specialist jobs. Programming plans separate implementation, test authoring, and test execution; runtime validation requires the test job order and successful shell evidence. |
| [Grader](../mananbot/routing.py#L113) | Reviews every subtask result together against the criteria and requests revisions when needed. |
| [Delivery check](../mananbot/routing.py#L119) | Lets the front agent verify that the senior supervisor's approved result matches the request before returning it. |

## Specialist output

| Instruction | Job |
| --- | --- |
| [Attachment questions](../mananbot/attachments.py#L29) | Guide local models to describe or transcribe attached media for use by other workers. |
| [Text and code production](../mananbot/flow.py#L271) | Requests the deliverable in the requested format and prevents unsupported claims about tool execution. |
| [Media preparation](../mananbot/flow.py#L354), [speech extraction](../mananbot/flow.py#L372), and [media parameters](../mananbot/media.py#L197) | Keep media workers within their assigned output, request essential missing details, and produce the local generator's bounded inputs. |

