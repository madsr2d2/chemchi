# The agent proposes the reacting pair from candidate sites
Superseded by ADR 0023: the Reacting pair is retired; a Candidate starts from the Start pool and pushes a shortlist of its poses.

Amended 2026-11-18: `chemchi sites` is replaced by `chemchi describe`, which
lists the candidate sites with the constitution and the candidate pairs (ADR
0063). The references to `chemchi sites` below are that command's.

The reaction workflow's first step is now **Present the partners**. The agent
writes each partner's SMILES, builds the two drafts, lists each partner's
candidate reacting atoms with `chemchi describe`, shows the two jobs side by side
in the pair view, and proposes one atom on each partner as the reacting pair.
The person confirms the molecules and the pair in one answer. This reverses
#169's out-of-scope item, which left the reacting atoms to the person: the
person still decides, but decides on a proposal that rests on computed
candidate roles and GFN2 Fukui indices, not on the driving model's recall.
The candidate sites are the reason the proposal is worth making: a role says
what the atom is, and the index that fits the role ranks it within its role,
so the agent takes numbers from a list instead of counting atoms.

The product is still not guessed. Nothing in the first step writes a product
geometry or names one: the IRC from the found transition state names the
product, as #169 already decided.

A sub-second property calculation in a temporary folder is analysis, not a
job, and may run before consent. `chemchi describe --fukui` runs `xtb` on a copy of the
geometry in a fresh temporary folder that is deleted afterwards; it writes
nothing into the root and leaves no job there. An xtb or ORCA calculation that
writes into the root is still a job, and still waits for the person's consent.

The pair view is one pane holding the two molecules, not two panes. The step
needs one atom on each partner and a judgement about their contact together; a
second geometry pane would compete for the same terminal and buy nothing for
that judgement. The pane is read-only apart from the picks, and the two picked
atoms are turned to face each other so the proposed contact is visible at a
glance.

Partner structures may come from the agent's SMILES. `chemchi new --smiles`
embeds one conformer with RDKit and cleans it with MMFF, and the structures
need only be recognisable, because CREST searches the conformers afterwards.
The person confirms the molecule, not the coordinates: a partner that a SMILES
describes badly, such as a metal complex or a macrocycle whose ring shape
matters, still comes from a structure file the person gives.

`new --smiles` derives the charge and multiplicity from the SMILES. This
relaxes `new`'s rule that chemchi does not guess them: they are read from
the structure the person or the agent wrote, not guessed, and a `--charge`
that disagrees with the SMILES is refused while a disagreeing `--mult` is used
with a warning.

Rejected: leaving the reacting atoms to the person with no proposal, which is
the cost #169 accepted; guessing the product up front, which the IRC replaces;
treating the Fukui calculation as a job, which would put a sub-second
property calculation behind the consent for the reaction itself; two geometry
panes, for the terminal cost and no gain; and letting the agent write
coordinates, which puts a bad geometry where the person cannot see it.
