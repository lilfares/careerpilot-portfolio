"""A small, local skill ranker. Examples are synthetic; corrections are per Gmail account.
Only counts of approved skill labels are stored, never draft text or CV data.
"""
from collections import Counter,defaultdict
import re
from functools import lru_cache

TRAINING = [
    ('junior database analyst',('SQL','databases')),
    ('database developer',('SQL','databases')),
    ('data analyst',('SQL','Python')),
    ('business intelligence data analyst',('SQL','data analysis')),
    ('database administrator',('SQL','Oracle')),
    ('Oracle ERP consultant',('ERP','Oracle')),
    ('Oracle APEX developer',('Oracle APEX','SQL')),
    ('ERP technical analyst',('ERP','SQL')),
    ('Oracle integration consultant',('ERP','integration')),
    ('ERP functional consultant',('ERP','business analysis')),
    ('business analyst',('business analysis','Information Systems')),
    ('systems analyst',('systems analysis','Information Systems')),
    ('junior information systems analyst',('Information Systems','SQL')),
    ('mobile app developer',('Ionic','Angular')),
    ('mobile application engineer',('Ionic','REST APIs')),
    ('frontend web developer',('JavaScript','HTML')),
    ('front end engineer',('JavaScript','CSS')),
    ('Angular frontend engineer',('Angular','JavaScript')),
    ('web application developer',('JavaScript','Angular')),
    ('backend engineer',('Java','REST APIs')),
    ('back end developer',('Python','REST APIs')),
    ('Java software developer',('Java','SQL')),
    ('Python developer',('Python','SQL')),
    ('API integration engineer',('REST APIs','integration')),
    ('application integration specialist',('integration','REST APIs')),
    ('software developer',('Java','Python')),
    ('software engineer',('Java','Python')),
    ('junior programmer',('Python','Java')),
    ('full stack developer',('JavaScript','SQL')),
    ('cloud integration developer',('integration','REST APIs')),
    ('requirements business analyst',('business analysis','Information Systems')),
    ('backend programmer',('Java','REST APIs')),
    ('backend API developer',('REST APIs','Python')),
    ('systems integration specialist',('integration','REST APIs'))
]
def tokens(role):
    return set(re.findall('[a-z]+',role.lower()))-{'junior','graduate','entry','level','trainee','associate','general','inquiry','the','and','for'}
def fit(examples):
    weights=defaultdict(Counter)
    for role,pair in examples:
        for feature in tokens(role):
            for k in pair:weights[feature][k]+=1
    return weights
MODEL=fit(TRAINING)
def prioritize(role,options,feedback=None):
    votes=Counter()
    for term in tokens(role):
        totals=MODEL.get(term,{})
        for k,v in totals.items():votes[k]+=v/max(1,sum(totals.values()))*6
    for title,pair in TRAINING:
        exact=tokens(role)&tokens(title)
        if len(exact)>=2:
            for k in pair:votes[k]+=len(exact)*1.5
    for k in options:
        if re.search(r'(?<!\w)'+re.escape(k)+r'(?!\w)',role,re.I):votes[k]+=8
        if feedback:votes[k]+=15*feedback.get(k,0)
    return sorted(options,key=lambda k:-votes[k])
