from acad.titles import known_terms, sentence_case

OURS = [
    "A pairwise approach for fMRI group studies using BrainSync transform",
    "Region-specific concordance of interictal discharges in simultaneous SEEG-MEG source",
    "The FAST graph: A novel framework",
    "Functional significance of epileptogenic fast activity",
    "Exploring anemia's impact on brain microstructure",
]


def test_title_case_becomes_sentence_case_with_acronyms():
    terms = known_terms(OURS)
    assert sentence_case("A Network-Based Approach to Study of Adhd Using Resting State Fmri Data",
                         terms) == \
        "A network-based approach to study of ADHD using resting state fMRI data"


def test_first_word_after_colon_or_question_mark_is_capitalized():
    assert sentence_case("Untamed: Unconstrained Tensor Decomposition") == \
        "Untamed: Unconstrained tensor decomposition"
    assert sentence_case("“From rest to depressed”: reduced connectivity") == \
        "“From rest to depressed”: Reduced connectivity"
    assert sentence_case("Is It Inhibitory? A Study of Seizures") == \
        "Is it inhibitory? A study of seizures"
    assert sentence_case("Results from HBCD Release 1.0 Data") == \
        "Results from HBCD release 1.0 data"


def test_unknown_acronyms_and_camel_case_are_kept():
    assert sentence_case("Using The BrainSync Transform With XYZ-Based Maps") == \
        "Using the BrainSync transform with XYZ-based maps"


def test_shouting_titles_are_lowered_except_known_terms():
    assert sentence_case("SEEG ANALYSES OF ALZHEIMER'S DISEASE", known_terms(OURS)) == \
        "SEEG analyses of Alzheimer's disease"


def test_learned_spelling_wins_and_ambiguous_words_are_not_terms():
    terms = known_terms(OURS)
    assert terms["seeg"] == "SEEG"
    assert "fast" not in terms  # 'FAST graph' but also 'fast activity'
    assert sentence_case("rfDemons: Resting fMRI", terms) == "rfDemons: Resting fMRI"
    assert sentence_case("fmri of the brain", terms) == "fMRI of the brain"


def test_plain_punctuation():
    from acad.titles import plain_punctuation
    assert plain_punctuation("“From rest”: cingulate–dorsolateral high‐frequency") == \
        '"From rest": cingulate-dorsolateral high-frequency'
