// Narrative Report (hand-written, Typst markup). Computed values are available:
//   #numbers.journal, #numbers.conference, #numbers.first_author, #numbers.co_first_author,
//   #numbers.abstracts, #numbers.preprints   (counted from the data)
//   #facts.<name>.value, #facts.<name>.as_of (from data/facts.yaml)
// *bold*, _italic_, #underline[...]. Keep numbers computed or in facts.yaml, never typed.
// FICTIONAL example text.

#underline[Summary]: This is a fictional narrative that shows how the report is written. I am a scientist at Example Medical School who develops methods for studying brain networks with imaging.

#underline[Area of Excellence in Investigation]: I have published #numbers.journal journal articles and #numbers.conference conference papers, #numbers.first_author of them as first author. My software, ExampleTool, has been downloaded #facts.exampletool_downloads.value times (as of #facts.exampletool_downloads.as_of). The numbers in this paragraph are computed from the record, so they stay current without editing.

#underline[Teaching and Mentorship]: I teach an example course on imaging methods and supervise trainees in the Example Imaging Core. My mentees have presented their work at example meetings and received example awards.

#underline[Conclusion]: This paragraph sums up the case for promotion. Replace this file with your own narrative; keep numbers in `data/facts.yaml` or use the computed ones above.
