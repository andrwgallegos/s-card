// Run: node tests/parity.mjs
import fs from 'node:fs';
import assert from 'node:assert/strict';
import { scoreMessage, decide } from '../frontend/scorer.mjs';
const root=new URL('../',import.meta.url);
const model=JSON.parse(fs.readFileSync(new URL('frontend/public/model.json',root),'utf8'));
const vectors=JSON.parse(fs.readFileSync(new URL('evidence/parity_vectors.json',root),'utf8'));
let maximumError=0;
for(const v of vectors){
  const actual=scoreMessage(v.text,model).score;
  maximumError=Math.max(maximumError,Math.abs(actual-v.score));
  assert.ok(Math.abs(actual-v.score)<1e-10,`Python/JS mismatch for ${v.message_id}`);
  for(const p of model.profiles){
    const result=decide(v.text,p,model);
    assert.equal(result.modelLabel,v.score>=p.threshold?'spam':'ham');
    if (!result.review) assert.equal(result.label,result.modelLabel);
  }
}
for(const text of ['__proto__','constructor','Café naïve FREE prize!','', '😂 Win NOW!!!']){
  assert.ok(Number.isFinite(scoreMessage(text,model).score));
}
assert.equal(decide('test',model.profiles[0],model,{'test':'ham'}).reason,'Your local correction');
for (const value of ['645','  645  ','６４５','🤔']) {
  assert.equal(decide(value, model.profiles[0], model).label, 'review');
  assert.equal(decide(value, model.profiles[0], model, {[value]: 'ham'}).label, 'ham');
}
const relaxed = {...model.profiles[0], threshold:0.9};
assert.equal(decide('You have an important customer service announcement from PREMIER.', relaxed, model).review, 'service');
assert.equal(decide('Can you call customer service for me?', relaxed, model).review, '');
console.log(JSON.stringify({checked:vectors.length,maximum_absolute_error:maximumError,raw_decision_parity:true,review_cases:5},null,2));
