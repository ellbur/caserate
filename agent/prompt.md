Find the best case to cite for this legal proposition:

<proposition>
{proposition}
</proposition>

Another agent has been given the same proposition and the same collection of cases. A grader will read both answers and the cases they cite, and pick the better one. Your goal is to submit a better citation than the other agent does.

This is the prompt the grader will be given:

<grading_prompt>
{grading_prompt}
</grading_prompt>

# What to submit

One case from the collection, cited with a pin cite to the page that supports the proposition, and a parenthetical if it helps. Deliver it with `submit-answer`. Only a submitted answer counts; what you write in your messages is not graded. You can submit again to replace your answer, and the last one is graded. Read the pages you cite before you submit.

The collection covers the Massachusetts Supreme Judicial Court and Appeals Court from 1996 to September 2017. It has no older cases and no cases from other courts. Assume every case in it is still good law.

# Your tools

You have a shell with no internet access. Your working folder is empty and is yours to use for files. The usual Linux programs are there, plus these commands, which are the only way to reach the cases:

{commands}
`get-case` opens at most {max_cases} different cases. Opening the same case again does not count.

# Your limit

You may use {limit} tokens of context. Everything in this conversation counts: these instructions, your thinking, your commands and everything they print. Nothing is removed as you go. A full opinion is often 5,000 to 15,000 tokens, so it can pay to save one to a file and read only the parts you need. Command output over 150 KB is cut.

You will be told how much is left as you go. When it runs out, the only thing you can still do is submit an answer, so submit one before then and improve on it if you have room. When you are satisfied with your answer, stop.
