import tempfile
from pathlib import Path
from unittest.mock import patch
from datetime import datetime
import pytest
from app import autoprotocol as AP, profiles, prompts, summarizer

def profile(pid, target):
    return {'id':pid,'name':pid,'host_name':'','shared_doc':'https://docs.google.com/document/d/'+target+'/edit','style':'formal'}

def test_source_profile_and_changed_document():
    a=profile('A','A'*24)
    e={'recording_profile_id':'A','recording_doc_id':'A'*24,'recording_local_only':False}
    with patch.object(profiles,'get',return_value=a):
        assert AP.history_profile(e,False)==(a,True)
        assert not AP.history_profile(e,True)[1]
        assert not AP.history_profile({**e,'recording_local_only':True},False)[1]
    with patch.object(profiles,'get',return_value=profile('A','B'*24)):
        assert not AP.history_profile(e,False)[1]
    with patch.object(profiles,'get',return_value=None):
        assert AP.history_profile(e,False)[0]['id']=='unknown'
        assert not AP.history_profile({'profile_id':'A'},False)[1]

def test_no_cross_profile_or_legacy_upload(tmp_path):
    p=tmp_path/'meeting.txt';p.write_text('Решили перенести обсуждение.',encoding='utf8')
    a=profile('A','A'*24);b=profile('B','B'*24)
    e={'local_path':str(p),'started_at':'2026-12-24','recording_profile_id':'A','recording_doc_id':'A'*24,'recording_local_only':False}
    with patch.object(profiles,'get',return_value=a), patch.object(AP.google_docs,'is_configured',return_value=True), patch.object(AP.google_docs,'add_tab',return_value=('fake-url','title')) as send, patch.object(AP.history,'update_entry'):
        AP.run(e,b)
        assert send.call_count==0
        AP.run({'local_path':str(p),'started_at':'2026-12-24','profile_id':'A'},a)
        assert send.call_count==0
        AP.run(e,a)
        assert send.call_count==1 and send.call_args.args[0]==a['shared_doc']
        AP.run({**e,'summary_doc_url':'prior'},a)
        assert send.call_count==1

def test_prompt_safety_custom_and_footer():
    t=AP.manual_prompt('Слова из встречи',{'prompt':'custom {host}','host_name':''},datetime(2026,12,24))
    assert t.startswith('custom Руководитель')
    assert '<<< СТЕНОГРАММА >>>' in t
    assert prompts.upgraded_prompt('мой шаблон','formal')=='мой шаблон'
    assert all('не назначай их сам' in text for _,_,text in prompts.STYLES)
    assert 'Руководитель' in summarizer.footer({'host_name':''})

def test_bad_date_or_empty_no_upload(tmp_path):
    p=tmp_path/'meeting.txt';p.write_text('',encoding='utf8')
    with patch.object(AP.google_docs,'add_tab') as send:
        with pytest.raises(ValueError): AP.run({'local_path':str(p),'started_at':'bad'},profile('A','A'*24))
        with pytest.raises(ValueError): AP.run({'local_path':str(p),'started_at':'2026-12-24'},profile('A','A'*24))
        assert not send.called
