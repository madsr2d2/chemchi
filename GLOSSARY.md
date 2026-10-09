# orcamon

The vocabulary of watching and querying ORCA, xtb and CREST jobs: how the
monitor names a job, where it stands, and what about it needs attention.

## Language

**Job**:
One ORCA, xtb or CREST calculation found under the monitored root.
_Avoid_: run, calculation

**Label**:
The path of a job's directory relative to the root, e.g. `calc/opt1`; how a
job is named in the list.
_Avoid_: name, id, key

**Stem**:
The base name of a job's input, without extension (`opt1` from `opt1.inp`);
a job's identity within its directory.
_Avoid_: name, basename

**Shown file**:
The file the job list names for a job: its log once there is one, else its
input or job file.
_Avoid_: output, filename

**Needs a look**:
A job that is not at rest, or carries any attention flag: status running,
stalled?, quiet, queued, failed or stopped, or any flag.
_Avoid_: interesting, flagged

**Attention flag**:
One finding about a job a person should look at, independent of its status;
a finished job may carry any number of them.
_Avoid_: warning, error

## The jobs list

**Tree**:
The default jobs list, each job folded under the folder of its directory.
_Avoid_: hierarchy, structure

**Flat list**:
The jobs list with its Tree folded away, each row showing a job's Label, cut
from the front with a leading `…` when too long for its column; shown while a
Search or a Sort is active.
_Avoid_: sorted view, filtered list

**Search**:
Filtering the jobs list to the jobs whose Label or Shown file matches a typed
query, by case-insensitive subsequence, with substring matches listed first.
_Avoid_: find, filter

**Sort**:
Ordering the Flat list by the status column (needs a look first) or the job
column (by Label), chosen by clicking that column's header or pressing its
key.
_Avoid_: order, group
