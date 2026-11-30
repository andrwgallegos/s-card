// Browser-compatible evaluator for the separately versioned transfer study.
import {scoreCharacterModel} from './character-model.mjs';

export function studyText(text) {
  return text
    .replace(/<[A-Za-z_][^<>\r\n]{0,80}>/g, ' ')
    .replace(/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/gi, ' email ')
    .replace(/(?:https?:\/\/|www\.)[^\x09-\x0d <>]+|\b(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,24}(?:[/?#][^\x09-\x0d <>]*)?/gi, ' link ')
    .replace(/\+?[0-9][0-9() .-]{5,}[0-9]/g, ' number ');
}

export function scoreStudyCharacter(text, model, profileId = 'protect') {
  if (typeof text !== 'string' || text.length > 5000 || /^\p{Nd}+$/u.test(text.trim())) {
    return scoreCharacterModel(text, model, profileId);
  }
  return scoreCharacterModel(studyText(text), model, profileId);
}
