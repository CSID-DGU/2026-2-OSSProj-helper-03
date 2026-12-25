"""④ 위치 추적: 대본을 이어 붙인 자모 글자열 + 큐 경계표 위에서 현재 위치를 따라간다.

- 짧은 인식 결과("거야" "뭐야")는 버린다 (min_jamo)
- 현재 위치 근처 [-back, +ahead] 큐만 본다 → 반복 후렴 · 짧은 글자 가짜 일치를 줄임
- 앞으로 1~2큐는 바로 이동, 그보다 큰 이동은 같은 곳이 연속으로 나와야 이동
  (긴 문장이 아주 잘 맞으면 앞으로 크게 가도 바로 이동)
- 몇 번 연속 안 맞으면 '놓침' → 현재 위치부터 대본 끝까지 다시 찾는다

기준값은 1차 데이터 실험의 추천값 (accept 65, ahead 15, strong 85).
2차 개선 (사람 정답 라벨로 측정, eval/run_eval.py):
- 맞은 구간의 끝을 현재 위치로 (anchor="end") — 한 조각에 큐가 여러 개 들어 있을 때 덜 늦음
- 한 번에 4큐까지 바로 이동 (small_step=4) — 짧은 대사가 빠르게 오가는 구간
- 놓친 상태에서는 가까운 범위부터 다시 찾기 (near_first) — 반복 후렴 · 같은 대사로 잘못 점프 방지
3차 (이탈 감지와 함께):
- 놓친 뒤 다시 찾는 범위를 현재 장면 + 다음 장면으로 제한 (큐에 막 · 장 정보가 없으면 lost_window 큐)
- 앞으로 2큐 넘게 이동할 때, 건너뛴 대사 중 최근 인식 글자에 없는 것을 Step.skipped 로 알려 줌 (누락 근거)
- 들었던 큐를 기억해 두고, 그 큐로 되돌아가면 Step.again (반복 근거)
- 멀리 있는 큐와 가까운 큐가 똑같이 맞으면 가까운 쪽 (같은 대사가 대본에 두 번 있을 때 잘못 점프 방지, prefer_near)
4차 (큰 이동 확인 강화, 인식 글자의 소리 끝 시각을 같이 받음):
- 큰 이동 후보는 pending_sec 초 안에 다시 나와야 인정 — 전에는 1분 넘게 지난 후보가 남아 있다가
  엉뚱한 말 한 번으로 10큐 넘게 튀었다 (엉뚱한 대본 시험에서 5큐 넘는 이동 6번 → 0번)
- 지나칠 대사를 사람이 말할 수 있는 빠르기(pace 음절/초)보다 빨리 지나가면 긴 문장 즉시 이동을 막고
  확인을 한 번 더 받는다. 뒤처졌다 따라잡는 이동은 그대로, 몇 초 만에 대본을 크게 건너뛰는 이동만 신중하게
  (반복 후렴이 10큐 뒤 같은 가사와 100점으로 맞아 튀던 것을 막음)
- 소리가 겹치는 조각(3초 조각을 1.5초마다)은 확인 한 번으로 치는 방법도 해 봤지만 반복 감지를 놓쳐서 뺐다
- 짧은 대사(1~3음절, 글자가 적어 맞춰 볼 수 없음) 넘기기도 해 봤다: 방금 맞은 뒤 짧은 말이 들리고 다음 큐가
  짧은 대사면 한 칸. 짧은 대사가 몰린 구간의 대사 정확도는 그대로였고, 애드리브 구간에서 앞서 가서 뺐다
5차 (먼 대사로 튀지 않게):
- "무슨 말인데요?" 같은 흔한 한마디 애드리브가 20큐 뒤 대사와 같으면, 겹친 조각(3초를 1.5초마다)에 같은 말이
  두 번 들어가 확인 두 번이 채워져서 20큐를 건너뛰었다. 한번 멀리 튀면 뒤로는 back 큐만 찾으므로 스스로 못 돌아온다.
- 공연은 대본 순서대로 가므로, 앞으로 far 큐 넘게 가는 이동은 '따라잡기'만 한다 (_caught_up).
  최근 몇 초 동안 그 근처 대본을 far_jamo 자모(약 16음절) 넘게 '한 줄씩 들었고' (_heard_near), 그중
  ① 서로 다른 대사를 far_lines 줄 넘게 들었거나 (배우가 거기서 대본을 이어 가고 있음. 노래 · 인식 끊김으로
     뒤처졌다가 따라잡는 경우. 애드리브 한마디는 한 줄과만 맞는다), 또는
  ② 지나칠 대사 중 못 들은 것을, 최근 quiet_sec 초 동안 인식 글자가 없던 시간(인터넷 · 마이크 끊김, 인식 실패)에
     배우가 다 말할 수 있었을 때 (pace). 이때는 근처 대본을 far_jamo 의 quiet_part(절반)만 들어도 됨
  말소리를 계속 듣고 있었는데 멀리 있는 대사 한두 줄과 비슷한 말이 나오면, 아무리 비슷해도 애드리브 · 우연으로 보고
  그 자리에 머문다 (이탈 알림이 뜨고, 배우가 정말 크게 건너뛰었으면 오퍼레이터가 대본 줄을 눌러 맞춤)
- ② 만으로 했더니 실시간 측정에서 구글 한도 초과로 13초 끊긴 뒤 노래 구간(가사는 들려도 잘 안 맞음)에서
  #18~#28 을 순서대로 들으면서도 못 따라가 공연 녹음 정확도가 62 → 23% 였다 (끊긴 시간이 헛이동 한 번에 지워진 것도).
  ① 을 넣고 끊긴 시간을 최근 30초로 세니 59%, ② 의 근거를 절반으로 낮추니 61.5% (애드리브로 튀는 비율은 그대로)
- 저장된 공연 · 이탈 녹음에는 4큐 넘는 이동이 없어서 평소 추적은 그대로
6차 (줄 끝에서 다음 줄로 미리 넘어가지 않게):
- 현재 위치를 '맞은 구간의 끝'이 아니라 '구간 안에서 실제로 같은(3자모 넘게 이어진) 마지막 글자'로 본다 (anchor="matched").
  partial_ratio 의 구간은 인식 글자 길이만큼이라, 인식 글자에 대본에 없는 글자가 섞이면("따라" → "따라서", 줄 끝 뒤 애드리브 첫마디)
  구간이 다음 줄 첫 글자까지 넘쳐 줄을 다 말한 순간 다음 줄로 넘어갔다. 그 뒤 애드리브가 오면 말하지 않은 다음 줄이 계속 보였다.
  마이크 발표 시험 4번 모두 애드리브 동안 제자리. 저장 기록 5벌 정확도 −0.1 ~ −1.1점 (미리 넘어간 것이 우연히 ±1큐에 맞던 몫),
  도달 지연 중앙값 · 이탈 감지는 그대로. HELPER_ALIGN=anchor=end 면 예전과 같음
7차 (반복 · 누락 감지 보완, #39):
- 대본 힌트에 지나간 hint_back(2)줄도 넣는다. 힌트가 현재 + 다음 3줄뿐이라 소리가 애매하면 음성인식이 다음 줄을
  그대로 베꼈고(누락 A3: 잘린 27 · 28번을 적어서 들은 것으로 처리), 배우가 되돌아가 말한 줄은 힌트에 없어 빈 결과가
  나왔다(반복 B1). 실시간 측정(이탈 녹음 2개 + 원본 2번, 11/18): 이탈 9건 중 7 → 8건, 유형 맞음 6 → 8,
  잘못된 알림 14.6분에 1 → 0건. dev_a 를 한 번 더 재도 같았다 (A3 은 힌트가 퍼져서 다음 줄을 덜 베낌).
  원본 ±1큐 정확도 평균 87.4 → 87.7%, 도달 p90 4.7 → 3.9초. 남은 A4 는 되돌아간 줄을 힌트에 넣어도 음성인식이 빈 결과
- 해 봤지만 뺀 것: 끝까지 들었던 줄을 겹치지 않는 조각에서 처음부터 다시 들으면 반복으로 보기 (A4 는 잡지만 노래 ·
  침묵 구간에서 지금 줄 힌트를 베낀 글자에 걸려 잘못된 반복 알림이 11분에 14건), 지나친 줄은 겹치는 두 조각에서 들려야
  들은 것으로 보기 (줄이 조각 맨 앞에 걸리고 앞 조각이 빈 결과면 정상도 한 번만 들려서 잘못된 누락 알림 · 반복을 놓침)
8차 (힌트 베끼기 · 인식 끊김에 덜 속게. 빠른 설정 2.5/1초에서 이탈 감지가 줄던 것):
- echo_filter: 근처 대사(지나간 줄 ~ 다음 줄)가 원문 그대로 대본을 거슬러 가는 순서로 들어 있으면 힌트를 이어 붙여 베낀
  것으로 본다. 아직 안 온 줄(다음 대사)의 원문을 먼저 지우고, 남은 글자에도 두 줄 넘게 거꾸로 들어 있으면 통째로 버린다
  (원본 녹음 끝 무음에서 지금 줄 56, 지나간 줄 55 · 53 의 원문을 힌트 순서대로 이어 적어 냄)
- end_check: 앞으로 새 줄로 넘어간 근거가 그 조각 하나뿐이면, 소리가 END_OVERLAP 초 넘게 겹치는 다음 조각(빈 결과는 빼고)에도
  그 줄이 있는지 본다. 없으면 힌트를 베낀 글자로 보고(소리가 애매하면 다음 대사를 그대로 적어 냄) 안 들린 줄로 센다 (누락 A1)
- dropout_guard: 지나친 줄 중 안 들린 대사를, 마지막으로 위치를 확인한 뒤 소리는 컸는데(loud) 인식이 비어 있던 시간 동안
  사람이 다 말할 수 있었으면 누락으로 세지 않는다 (원본 녹음 잘못된 누락 알림). 배우가 쉬는 동안(A1 은 -40dBFS)과 말하는데
  인식이 빈 경우(-21 ~ -24dBFS)를 소리 크기로 가른다. 소리 크기를 모르면(loud=None) 세지 않는다
- repeat_confirm: 앞 줄로 돌아갈 후보가 나온 뒤, 그 앞 줄에서 시작해 지금 줄로 이어지는 말이나 긴 줄(RESTART_JAMO 넘게)을
  처음부터 다시 하는 말을, 지금 줄을 마지막으로 들은 조각과 소리가 안 겹치는 조각에서 들으면 반복으로 본다 (Step.again).
  추적기가 지금 줄에 머물러도 반복을 알 수 있다 (반복 A4 · B3). 7차에서 뺀 '처음부터 다시'를 돌아갈 후보가 있을 때로 좁힌 것.
  이어지는 말은 돌아갈 줄을 지금 줄보다 먼저 들었을 때만 본다 (두 줄을 한 조각에서 처음 같이 들었으면 힌트를 베껴 앞질러 감)
  저장된 인식 기록으로 다시 돌린 결과 (11/18): 빠른 설정(2.5/1초, 같은 요청 2번) 이탈 9건 중 5 → 8건, 기본 설정(3/1.5초)
  7 → 8건, 잘못된 알림은 둘 다 0건 그대로. 다른 설정으로 잰 기록도 찾은 수는 같거나 늘고 잘못된 알림 0건 그대로.
  원본 녹음 22벌 76분 잘못된 알림 11 → 8건, ±1큐 정확도 평균 87.3 → 87.4%, 도달 지연 그대로
9차 (화면에 한 번도 안 뜨는 줄, 11/19):
- 고정 시험 세트의 '안 보임' 40건 중 16건은 화면의 짧은 대사 묶어 보이기로 뜨는 줄이었고, 남은 24건은 빠른 주고받기
  (6 ~ 11음절을 1.1초 안에 말함, 한 조각에 다음 줄까지 들어가 바로 뒤 줄로 감) 10건, 노래 12건, 이탈 바로 뒤 2건.
  거의 다 한 줄을 건너뛰고 바로 다음 줄로 간 경우라, 지나친 줄 중 말한 것으로 보이는 줄을 Step.passed 로 알려 준다.
  화면은 이 줄을 송출 칸에 지나간 줄로 보여 준다 (11/26부터 참고로만, 관객 화면에는 안 보냄). 작은 이동(small_step 이하)만 (크게 건너뛴 이동은 잘못 튄
  것일 수 있음). 대사는 누락 근거가 없고 최근 인식 글자로 줄 자모의 HEARD_PART 넘게 들었어야 한다. 앞 줄과 같은 낱말만 겹쳐도
  heard_score 는 넘어서, 말하지 않은 줄이 붙었다 (대사 입력 시험). 가사는 노래 인식이 약해서 누락 근거만 없으면 넣는다
- 빠른 주고받기에서 두 사람이 겹쳐 말한 조각(2.5초에 29 ~ 30음절)이 너무 빠른 말로 걸러져서, 그 줄들을 못 들은 것으로 보고
  잘못된 누락 알림이 났다 (빠른 설정 원본 녹음의 1건). 거르기 기준을 초당 10 → 12음절로 (engine/pipeline.py)
- 저장된 인식 기록으로 다시 돌린 결과 (eval/suite.py 의 '화면 안 보임', '잘못 띄움'): 고정 시험 세트 원본과 이탈 녹음 6벌에서
  안 보임 40 → 38건, 휴대폰 자막에 못 뜬 대사는 짧은 대사 묶어 보이기만으로 22건, 지나간 줄까지 1건. 말하기 전에 띄운 줄 2건.
  원본 녹음 22벌 76분: 안 보임 255 → 화면 안 보임 64건, 띄운 지나간 줄 193줄 중 27줄이 말하기 전 (대부분 노래에서 추적기가
  앞서 간 경우). 빠른 설정 원본 녹음은 잘못된 알림 1 → 0건, ±1큐 94.1 → 95.1%. 이탈 감지는 그대로
10차 (화면 '불확실' 표시를 믿을 만하게, 11/19):
- 화면에 보내는 신뢰도가 '이번 인식 글자의 맞춤 점수'라서, 화면이 0.6 미만일 때 띄우는 '불확실'이 틀린 화면을 못 가려냈다.
  애드리브나 잡음처럼 안 맞는 말이 들려도 화면 줄은 대개 맞기 때문 (지금 설정 기록 16벌: 불확실일 때도 아닐 때도 ±1큐 85%)
- 신뢰도를 '화면 줄을 믿을 만한 정도'(confidence)로 바꾼다: 마지막으로 위치를 확인한 점수. 그 점수가 UNSURE_SCORE 미만이거나
  (약하게 맞아서 옮김), 지금 줄이 힌트를 베낀 것으로 의심되거나(end_check), 큰 이동 후보가 기다리는 중(배우가 앞서 가 있을 수
  있음)이면 UNSURE_CONF 로 낮춘다
- 저장 기록 0.5초 표본: 인식이 끊기거나 나빴던 예전 기록 29벌에서 불확실일 때 ±1큐 61%, 아닐 때 84%, 틀린 화면의 33%를 미리
  표시 (예전 방식은 75% / 81%, 17%). 지금 설정 기록 16벌에서는 틀린 화면이 대부분 확신한 채 뒤처진 경우(빠른 주고받기, 노래)라
  둘 다 잘 못 가려내지만, 불확실을 덜 띄운다 (16 → 13%, 그때 81% / 아닐 때 85%)
11차 (표시 빠르게 · 짧은 말에 앞으로 튀지 않게, 11/30):
- 새 줄 첫 조각에는 한 낱말만 들어 있는 일이 많아서("내가", "좁고") min_jamo 미만으로 버리고 다음 조각(1초 뒤)을 기다렸다.
  바로 앞 인식에 지금 줄 끝이 있었고 그 낱말(자모 prefix_jamo 넘게)이 다음 줄 첫머리와 같으면 바로 다음 줄로 (_next_line_head)
- 4큐 안 이동은 짧은 조각 하나로도 바로 옮겨서, 2차 데이터에서 "미치겠네" 같은 한마디에 안 들린 줄을 건너뛰어 2 ~ 3줄
  앞서 갔다 돌아왔다. 안 들린 줄을 건너뛰는 이동인데 인식 글자가 short_skip 자모보다 짧으면 큰 이동처럼 한 번 더 확인
- 11/30 최종 기록 4개를 다시 돌리면: 2차 같은 큐 63.3 → 67.1%, 도달 중앙 2.2 → 2.0초 (2차 이탈 2.8 → 2.0초), ±1큐
  97.1 → 97.3%, 1차는 그대로. 자동 송출 시뮬레이션 틀린 줄 6.0 → 5.2%, 미리 나간 줄 7.9 → 6.2%. 이탈 감지는 그대로이고
  누락 시험의 정답 밖 알림이 줄어서(8 → 5건) 감지기의 누락 확인(skip_confirm)은 기본에서 끔 (누락 알림 약 1초 빨라짐)
- 대본에 없는 짧은 감탄사("뭐? 응. 뭐?", "응? 응?")가 안 맞는 말로 두 번 들려 애드리브 알림이 났다 (11/30 배포본 확인,
  1차 원본 30초). 안 맞는 말인데 서로 다른 글자가 filler_syl 개보다 적으면 들은 말로 세지 않는다. 늘린 시험에서는
  1차만 노래 옆 애드리브 · 누락 · 반복을 1건씩 덜 찾고 1차 반복 시험의 잘못된 알림 1건이 없어짐
- short_skip 이 whisper(3초마다 결과)에서는 짧은 줄 몇 개를 한 조각에 지나가는 보통 이동까지 막아 1차 53.4 → 42.0% 로
  떨어졌다. 마지막 확인 뒤 건너뛴 줄을 short_pace(5음절/초)로도 다 말할 수 없을 만큼 빨리 지나갈 때만 확인한다.
  whisper 1차 53.4%, 2차 91.3%, chirp 기록은 거의 그대로 (자동 송출 틀린 줄 5.2 → 5.3%)
- 큰 이동 후보와 따라잡기 근거를 보는 시간 pending_sec(9초)는 결과가 1초마다 오는 chirp 에 맞춘 값이었다. whisper 는
  3초마다 결과라 9초에 결과가 3개뿐이어서 근처 대사를 far_lines 줄 넘게 들을 수 없었고, 한 번 위치를 잃으면 대사를
  제대로 알아들어도 따라잡지 못했다 (2차 공식 대본 삭제 버전: 237초부터 끝까지 한 줄에 머묾, 41.6%).
  최근 결과 간격의 중앙값 × pending_results(6)가 더 길면 그만큼 본다 (whisper 18초, chirp 는 그대로 9초)
12차 (공식 대본의 한 줄 반복, 12/1):
- 2차를 공식 대본(한 줄 = 큐, 줄이 짧음)으로 바꾸자 1줄 되풀이 시험 대사 장면이 10/23 으로 떨어졌다. 되풀이한 줄이 짧아
  조각 하나에만 깨끗이 들어가서, 앞 줄로 돌아갈 후보가 한 번만 나오고 확인(confirm 2)을 못 채움
- 대본 자모 위치마다 처음 들은 조각의 끝 시각(first_heard)을 적어 둔다. 이번 조각이 맞은 글자 중 지금 줄보다 앞 줄(들었던
  대사)의 글자를, 이 조각이 시작하기 reheard_gap 초 넘게 전에 끝난 조각에서 이미 들었고 그 양이 reheard 자모 넘으면 배우가
  그 말을 다시 한 것으로 보고 확인 한 번으로 돌아간다 (Step.again). 같은 소리를 겹치는 조각이 다시 알아들은 것은 조각 끝이
  이 조각 시작보다 늦어서 안 세고, 조각 첫머리에서 바로 앞 낱말을 힌트대로 이어 적은 것은 reheard_gap 으로 거름.
  반복을 확인하면 그 줄부터 처음 들은 시각을 지운다 (오퍼레이터 위치 맞추기도)
- 지금 줄이 가사(노래 중 후렴이 앞 줄과 같음)거나, 결과가 reheard_max_gap 초보다 드물면(whisper 3초, 예전 1.5초 설정:
  앞 조각 글자를 되풀이해 내놓는 일이 많음) 안 본다. 스트리밍 · 대사 입력(조각 시작 시각 없음)도 안 본다
- 저장 기록으로 다시 돌린 결과: 1줄 되풀이 2차 대사 10/23 → 15/23 (정답 밖 알림 1 → 0), 2줄 되풀이 2차 15/17 → 16/17,
  1차 노래 옆 0/1 → 1/1 (정답 밖 1 → 0). 이탈 없는 저장 기록 155벌 805분에서 이 규칙은 한 번도 안 걸려서 잘못된 알림 ·
  ±1큐 그대로, 대본 삭제 · 끼움 시험과 이탈 녹음도 그대로
- 해 봤지만 뺀 것: 지금 줄에 머물 때도(앞 줄 + 지금 줄이 한 조각) 반복으로 보기 (1차 되풀이 +1건이지만 정답 밖 알림이 늘고
  whisper 예전 기록에 잘못된 반복 알림), 앞 줄로 돌아갈 후보가 strong 점수면 확인 한 번으로 (2차 16/23 이지만 저장 기록
  잘못된 알림 google +5 · whisper +13)
13차 (힌트 베끼기로 노래 가사를 건너뛰어 앞서 가지 않게, 12/1):
- chirp 가 노래를 잘 못 알아들으면 힌트에 든 짧은 다음 대사를 그대로 적어 낸다. 1차 노래 #43 을 부르는 중에 2줄 뒤 대사
  "자, 해보자!"(#45) 원문만 나와 바로 #45 로 가서, 자막 자동 넘기기가 그 줄을 말하기 7.5초 전에 보냈다.
  short_skip 은 건너뛰는 줄 중 대사만 봐서 가사 줄을 건너뛰는 이 이동을 못 막았다
- copy_skip: 인식 글자가 2줄 넘게 앞 줄 하나의 원문뿐이고(그 줄 자모 copy_jamo 이하), 건너뛸 줄 중 최근 인식 글자로 못 들은
  가사가 있으면 큰 이동처럼 한 번 더 확인한다. 건너뛸 줄이 대사뿐이면 보지 않는다 (whisper 가 대사 한 줄을 못 듣고 다음 줄을
  제대로 들은 이동까지 막혀 1차 ±1큐가 최대 11점 떨어졌다). 긴 줄까지 보면 whisper 기록이 1 ~ 15점 떨어져서 짧은 줄만
- 저장 기록으로 다시 돌린 결과: 정답 있는 네 녹음 ±1큐 · 도달 · 이탈 감지 · 잘못된 알림 그대로, 같은 큐 1차 53.3 → 55.8%,
  1차 이탈 55.0 → 57.5%. 자동 넘기기는 #45 를 말하기 0.5초 전에 보냄 (전에는 7.5초 전). 저장 기록 155벌: chirp 54벌 ±1큐 평균
  79.45 → 79.67%, 잘못된 알림 58건 그대로 (3건 늘고 3건 줄음), 그 밖(whisper 등) 101벌 40.35 → 40.34%, 127 → 124건.
  대본 삭제 · 끼움 · 되풀이 시험 그대로
- 해 봤지만 뺀 것: 너무 빠른 결과(힌트를 이어 붙여 베낌)에서 이미 지나온 줄 원문을 지우고 남은 글자를 쓰기. 2차 노래 189초에서
  0.5초 빨라졌지만, 대사 끝에 힌트로 붙은 다음 줄로 미리 넘어가 chirp 기록 잘못된 알림 58 → 75건, ±1큐 79.45 → 79.07%.
  노래에서 이미 끝까지 들은 지금 줄 원문이 다시 나오면 다음 줄로 한 칸 (베끼기를 버리기만 해서는 정답 라벨로 찾은 베끼기를
  다 지워도 늦음이 안 줄어서 생각했지만, 줄 끝에서 미리 넘어가는 동작이라 6차와 어긋나 재지 않음)
14차 (울림이 큰 곳에서 힌트 베끼기가 이어질 때 화면 줄 짐작, 12/8, 기본은 끔):
- 2차 울림 모의 기록(울림 3m · 5m · 3m + 객석)에서 chirp 가 조각의 14 ~ 21% 에 힌트 줄을 힌트 순서 그대로 이어 붙여 내서
  (너무 빠름으로 걸러짐) 추적 위치가 멈췄다. 위치가 안 바뀌니 힌트도 그대로라 같은 베끼기가 끝까지 이어져, 울림 5m 는
  292초부터 끝까지 최대 8줄 늦었다. 베끼기는 늘 지금 줄부터 힌트 순서라 배우 위치를 알려 주지 않는다
- echo_pace: 들은 말 없이 베끼기 조각(근처 줄 원문 두 줄 넘게 + 다른 글자 ECHO_REST 이하)이 echo_after 번 이어지면,
  마지막으로 위치를 확인한 뒤 들은 말 없이 소리만 컸던(loud) 시간 × echo_pace 음절만큼 화면 줄(shown)만 앞으로 짐작한다.
  추적 위치(pos) · Step · 힌트는 그대로라 이탈 감지와 다음 맞춤은 끈 것과 같고, 짐작한 줄은 불확실로 보낸다(자동 송출 멈춤).
  들은 말이 오면 짐작을 버린다. 대사 줄만, 추적 위치에서 echo_max 줄까지, 장면이 바뀌거나 음향 · 암전 · 안내 큐가 있는 곳은
  안 넘는다 (긴 침묵 · 장면 전환 앞에서 미리 가지 않게)
- 저장 기록으로 다시 돌린 결과 (echo_pace=4): 2차 울림 모의 ±1큐 객석 92.2 → 92.3%, 3m 83.4 → 89.6%, 5m 72.7 → 83.7%,
  3m + 객석 66.9 → 74.4%. 고정 시험 세트 · 실시간 이탈 · 소리편집 기록 13벌 · 1시간 연속 chirp 기록 · 애드리브 시험(--all --reg)은
  ±1큐 · 이탈 감지 · 잘못된 알림 모두 그대로 (울림 모의 밖 저장 기록 186벌에서는 안 걸리고, 1시간 기록에서 1초 한 번)
- 해 봤지만 뺀 것: 소리 크기를 안 보고 흐른 시간으로 (장면 · 음향 제한 전에는 대본 삭제 기록 긴 침묵에서 앞서 가 2차 이탈
  ±1큐 95.2 → 92.8%), 장면 · 음향 제한 없이 (1시간 기록에서 극 끝 뒤 소리가 큰 동안 이어 붙인 다음 극 첫 줄로), 베낀 글자의 첫 줄을 근거로
  (늘 지금 줄이라 정보가 없음). 실제 공연에서는 화면 줄만 옮기고 힌트는 그대로라, 힌트를 짐작한 줄로 옮겨 베끼기 고리를
  끊는 방법은 실제 인식으로만 잴 수 있음
15차 (결과가 드문 whisper 에서 화면 줄 한 줄 앞당기기, 12/23, 기본은 끔):
- whisper 는 3초마다 결과가 와서 화면이 배우보다 중앙 4초쯤 늦다
- lead_pace: 위치를 확인할 때마다 지금 줄의 남은 음절을 lead_pace(음절/초)로 말할 시간을 적어 두고, 지나면 화면 줄(shown)만 한 줄
  앞으로 (파이프라인 심박이 1초마다 봄). 추적 위치 · Step · 힌트 · 이탈 알림은 끈 것과 같고, 앞당긴 줄은 불확실로 보낸다.
  장면 전환 · 음향 · 암전 · 안내 큐는 안 넘고, 지금 줄이 불확실하거나 알림이 떠 있거나 음성인식을 멈춘 동안에는 새로 안 앞당긴다
- 값(1)을 고를 때 안 쓴 저장 기록 51벌 (lead_pace=1, 묶음 평균 ±1큐): 1차 62.9 → 76.4%, 받아쓰기 녹음 89.3 → 92.7%, 2차 70.9 → 79.1% (1벌),
  대본 삭제 실시간 76.5 → 85.6%, 애드리브 끼움 64.8 → 76.3%. 나빠진 기록 0벌, 화면에 뜨기까지 중앙 4.0 ~ 4.6 → 2.2 ~ 2.7초.
  녹음은 같은 세 개라 새 공연에서도 같은지는 모름. chirp(1초마다 결과)에서는 재지 않음
- 나빠지는 것: 배우가 한 줄 끝에서 멈추면 다음 줄이 먼저 떠 있음 (이탈 중 앞서 있는 시간 6 → 60%, 두 줄 넘게는 5.4% 그대로)
- 해 봤지만 뺀 것: 불확실한 줄에서도 앞당기기 (±1큐는 많게는 3점 더 오르지만 그 줄이 자동 송출에서 빠져 나간 줄이 많게는 1.9점 줄어듦),
  두 줄까지 (이탈 중 두 줄 넘게 앞서는 시간 5.4 → 14.2%), 안 맞는 말 · 알림에서 추적 위치로 되돌리기 (화면이 뒤로 가는 일이 10분에 1 → 6번)
"""
import inspect
from bisect import bisect_right
from collections import deque
from dataclasses import dataclass
from itertools import accumulate

from rapidfuzz import fuzz
from rapidfuzz.distance import Indel, Levenshtein

from .cue_loader import TRACK_TYPES, Cue, syllables, to_jamo

# 먼 이동 근거: 대사 자모 중 인식 글자와 HEARD_BLOCK 자모 넘게 이어서 같은 부분이 HEARD_PART 넘으면 그 줄을 들은 것으로.
# 실제 인식 기록에서 말한 대사는 81% 가 넘고, 상관없는 대사는 대본에 같은 줄이 또 있을 때(1.9%)만 넘었다
HEARD_BLOCK, HEARD_PART = 4, 0.6
# 지금 줄을 처음부터 다시 하는 것으로 반복을 볼 때 줄의 최소 자모 수 (약 7음절). 이보다 짧은 줄은 한 조각에 통째로 들어감
RESTART_JAMO = 18
# 새 줄을 확인할 다음 조각은 그 줄로 넘어간 조각과 이만큼(초) 넘게 겹쳐야 함 (덜 겹치면 그 줄 소리가 이미 지나갔을 수 있음)
END_OVERLAP = 1.0
# 화면 줄을 믿을 만한 정도(confidence): 마지막 확인 점수가 이 아래면 불확실. 원본 22벌에서 80 미만으로 옮긴 뒤 화면은 54%만 맞았다
UNSURE_SCORE = 80.0
UNSURE_CONF = 0.5   # 불확실할 때 보내는 값 (화면은 0.6 미만이면 '불확실', ui/src/settings.ts DEFAULT_ALERT_THRESHOLD)
# 힌트 베끼기 조각(echo_pace): 근처 줄 원문이 두 줄 넘게 통째로 들어 있고, 그 밖의 글자가 이만큼(자모) 이하
ECHO_REST = 6
# 한 음절의 자모 수 (남은 글자를 말하는 데 드는 시간 계산용, lead_pace)
SYL_JAMO = 2.4

# 개선 전(엔진 서버 첫 버전) 설정. 평가(eval/run_eval.py --baseline)에서 비교용으로 쓴다.
BASELINE = dict(min_jamo=6, accept=65.0, back=3, ahead=15, small_step=2, confirm=2, lost_after=3,
                strong=85.0, strong_jamo=10, anchor="mid", widen=0, near_first=0, scene_limit=0, lost_window=0,
                prefer_near=0, pending_sec=0.0, pace=0.0, far=0)


@dataclass
class Step:
    status: str            # skip / move / stay / pending / miss / lost
    cue: Cue               # 이 단계 뒤 현재 위치
    score: float = 0.0     # 0~100
    cand: Cue | None = None  # 이번 인식이 가리킨 큐 (받아들였는지와 별개)
    skipped: tuple[Cue, ...] = ()  # 이번 이동으로 지나친 대사 중 최근 인식 글자에 없던 것 (누락 근거)
    again: bool = False    # 이미 들었던 앞 큐로 되돌아감 (반복 근거)
    passed: tuple[Cue, ...] = ()   # 이번 이동으로 지나친 줄 중 누락 근거가 없는 것 (화면이 송출 칸에 지나간 줄로 보여 줌)
    head: int = 0          # 맞은 말이 현재 줄 처음에서 몇 자모 뒤부터인가 (0 = 줄을 처음부터 말함). 이탈 감지기가 반복과 추적기 보정을 가르는 데 씀
    size: int = 0          # 이번 인식 글자 자모 수 (들은 말일 때). 이탈 감지기가 노래 중 긴 말을 가르는 데 씀
    extra: int = 0         # 이번 인식 글자 중 근처 대본으로 설명 안 되는 가장 긴 이어진 구간의 자모 수 (stay · move · miss 일 때, extra_check)

    @property
    def matched(self) -> bool:
        """이번 인식이 현재 위치를 확인했거나 옮겼는가."""
        return self.status in ("move", "stay")

    @property
    def heard(self) -> bool:
        """판단할 만한 말소리였는가 (너무 짧은 글자·빈 결과가 아님)."""
        return self.status != "skip"


class Aligner:
    def __init__(self, cues: list[Cue], track_types=TRACK_TYPES, start_id: int | None = None,
                 min_jamo=6, accept=65.0, back=3, ahead=15, small_step=4, confirm=2, lost_after=3,
                 strong=85.0, strong_jamo=10, anchor="matched", widen=0, near_first=1,
                 scene_limit=1, lost_window=30, recent=3, heard_score=60.0, prefer_near=1,
                 pending_sec=9.0, pace=8.0, far=4, far_jamo=40, far_lines=2, quiet_sec=30.0, quiet_part=0.5,
                 hint_back=2, dropout_guard=1, end_check=1, repeat_confirm=1, echo_filter=1, short_skip=14, prefix_jamo=4, filler_syl=3, short_pace=5.0,
                 pending_results=6, reheard=12, reheard_gap=1.0, reheard_max_gap=1.2, copy_skip=1, copy_jamo=12,
                 extra_check=1, echo_pace=0.0, echo_after=3, echo_max=4, echo_loud=1,
                 lead_pace=0.0):
        kept = [k for k, c in enumerate(cues) if c.type in track_types and c.jamo]
        self.items = [cues[k] for k in kept]
        if not self.items:
            raise ValueError("추적할 큐(대사·가사)가 없습니다.")
        # 큐 번호 → 위치를 맞출 줄. 추적하지 않는 큐(음향 · 암전 · 안내)는 바로 앞의 추적하는 줄, 앞에 없으면 첫 줄
        self.jump_idx = {c.id: max(0, bisect_right(kept, k) - 1) for k, c in enumerate(cues)}
        # i 줄과 다음 줄 사이에 추적하지 않는 큐(음향 · 암전 · 안내)가 있거나 장면이 바뀌는 곳 (echo_pace 가 안 넘어감)
        self.breaks = {i for i in range(len(kept) - 1)
                       if kept[i + 1] - kept[i] > 1 or self.items[i].scene != self.items[i + 1].scene}
        self.starts, s = [], 0
        for c in self.items:
            self.starts.append(s)
            s += len(c.jamo)
        self.text = "".join(c.jamo for c in self.items)
        # 큐까지 누적 음절 수 (지나친 대사를 말하는 데 드는 최소 시간 계산용)
        self.syl = [0, *accumulate(syllables(c.spoken) for c in self.items)]
        self.min_jamo, self.accept = min_jamo, accept
        self.back, self.ahead, self.small_step = back, ahead, small_step
        self.confirm, self.lost_after = confirm, lost_after
        self.strong, self.strong_jamo = strong, strong_jamo
        self.anchor = anchor          # 인식 글자가 맞은 구간의 어디를 현재 위치로 볼지: mid(가운데) / end(끝) / matched(실제로 같은 마지막 글자)
        self.widen = int(widen)       # 안 맞는 결과가 이어질 때마다 앞쪽 탐색 범위를 이만큼씩 넓힘
        self.near_first = int(near_first)  # 놓친 상태에서 먼저 가까운 범위를 찾고, 없을 때만 끝까지
        self.lost_hi = self._lost_ranges(int(scene_limit), int(lost_window))
        self.recent: deque[str] = deque(maxlen=int(recent))  # 최근 인식 글자 (자모) — 지나친 대사를 들었는지 확인
        self.heard_score = heard_score
        self.heard: set[int] = set()  # 들었던 큐 (위치로 확인했거나, 지나칠 때 최근 인식 글자에 있던 것)
        self.prefer_near = int(prefer_near)
        self.pending_sec = pending_sec  # 큰 이동 후보는 이 시간(초) 안에 다시 나와야 인정 (0 = 끝없이 기다림)
        self.pending_results = int(pending_results)  # 결과가 드물면 위 시간을 결과 이만큼 분량으로 늘림 (0 = 안 늘림)
        self.ends: deque[float] = deque(maxlen=9)    # 최근 인식 결과의 소리 끝 시각 (결과 간격 재기)
        self.pace = pace                # 사람이 말할 수 있는 가장 빠른 속도 (음절/초). 0 = 안 봄
        self.far = int(far)             # 앞으로 이만큼 넘게 가는 이동은 따라잡기일 때만 (0 = 안 봄)
        self.far_jamo = far_jamo        # 따라잡기 근거: 후보 근처에서 들은 대사들의 자모 수 합
        self.far_lines = int(far_lines)  # 후보 근처에서 서로 다른 대사를 이만큼 넘게 들었으면 따라잡기 (0 = 안 봄)
        self.quiet_sec = quiet_sec      # 인식 글자가 없던 시간을 최근 이만큼(초)만 센다
        self.quiet_part = quiet_part    # 끊긴 시간으로 따라잡을 때는 far_jamo 의 이만큼만 들으면 됨
        self.gaps: deque[tuple[float, float, bool | None]] = deque(maxlen=64)   # 인식 글자가 없던 조각 (소리 끝 시각, 길이, 소리가 컸나)
        self.hint_back = int(hint_back)  # 대본 힌트에 넣을 지나간 줄 수 (반복한 줄을 알아듣게)
        self.dropout_guard = int(dropout_guard)   # 인식이 비어 있던 동안 지나친 줄은 누락으로 안 셈
        self.end_check = int(end_check)           # 새 줄로 넘어간 근거를 겹치는 다음 조각으로 확인
        self.repeat_confirm = int(repeat_confirm)  # 돌아갈 후보 뒤 앞 줄부터 이어 말하거나 지금 줄을 다시 하면 반복
        self.echo_filter = int(echo_filter)       # 힌트를 통째로 베낀 결과(대본을 거슬러 가는 원문 이어 붙이기)는 버림
        self.filler_syl = int(filler_syl)         # 안 맞는 말인데 서로 다른 글자가 이보다 적으면("응? 응?") 감탄사로 보고 들은 말로 안 셈
        self.prefix_jamo = int(prefix_jamo)       # 짧은 조각이 다음 줄 첫머리와 같고 지금 줄 끝을 들었으면 바로 다음 줄로
        self.short_pace = short_pace              # short_skip 은 건너뛴 줄을 이 빠르기(음절/초)로도 못 말할 만큼 빨리 지나갈 때만 (0 = 늘)
        self.short_skip = int(short_skip)         # 안 들린 줄을 건너뛰는 작은 이동인데 인식 글자가 이 자모 수보다 짧으면 한 번 더 확인
        self.copy_skip = int(copy_skip)           # 인식 글자가 2줄 넘게 앞 짧은 줄 원문뿐이고 사이 가사를 못 들었으면 한 번 더 확인
        self.copy_jamo = int(copy_jamo)           # copy_skip 을 이 자모 수 이하 줄에만 (0 = 길이 상관없이)
        self.extra_check = int(extra_check)       # 대본으로 설명 안 되는 글자 길이(Step.extra)를 셈 (이탈 감지기의 먼저 약한 알림)
        # 힌트 베끼기가 이어지는 동안 화면 줄만 말 빠르기로 앞으로 (echo_pace 음절/초, 0 = 끔). 추적 위치 · Step 은 그대로
        self.echo_pace = echo_pace
        self.echo_after = int(echo_after)         # 베끼기 조각이 이만큼 이어져야 화면 줄을 옮기기 시작
        self.echo_max = int(echo_max)             # 화면 줄은 추적 위치에서 이만큼 줄까지만 앞으로
        self.echo_loud = int(echo_loud)           # 1 = 소리가 컸던(loud) 결과 시간만 말한 시간으로, 0 = 흐른 시간 그대로
        self.echo_run = 0                         # 들은 말 없이 이어진 베끼기 조각 수
        self.loud_said = 0.0                      # 마지막으로 위치를 확인한 뒤, 들은 말 없이 소리만 컸던 시간 (초)
        self._said_from: float | None = None      # loud_said 를 센 기준 (그때의 at)
        self._dt = 0.0                            # 이번 결과와 앞 결과의 소리 끝 시각 차이
        self.guess: int | None = None             # 베끼기 동안 화면에 보일 줄 (None = 추적 위치)
        self._last_t = ""                         # 이번 인식 자모 (echo_filter 뒤)
        # 결과가 드문 whisper 에서 화면 줄만 한 줄 앞으로 (lead_pace 음절/초, 0 = 끔). 추적 위치 · Step · 힌트는 그대로
        self.lead_pace = lead_pace
        self.led = False                          # 지금 화면 줄이 추적 위치보다 한 줄 앞인가
        self.lead_at: float | None = None         # 지금 줄을 다 말했을 것으로 보는 소리 시각 (None = 앞당기지 않음)
        self.reheard = int(reheard)       # 앞 줄 글자를 이만큼(자모) 넘게 '다시' 들으면 반복 (0 = 안 봄)
        self.reheard_gap = reheard_gap    # 다시 들은 글자는 이 조각 시작보다 이만큼(초) 넘게 먼저 끝난 조각에서 들었어야 함
        self.reheard_max_gap = reheard_max_gap   # 결과 간격 중앙값이 이보다 길면(whisper) 안 봄 (0 = 늘 봄)
        self.first_heard = [float("inf")] * len(self.text)   # 대본 자모 위치마다 처음 들은 조각의 끝 시각
        self.chunked = False             # 이번 결과에 조각 시작 시각이 있나 (스트리밍 · 대사 입력은 다시 들음을 안 봄)
        self._t = ""                     # 지금 보는 인식 자모 (맞은 글자 위치를 적는 데 씀)
        self.chunk_start = 0.0           # 지금 보는 인식 결과의 조각 시작 시각
        self.seen: dict[int, tuple[float, float, int]] = {}   # 줄별 (처음 · 마지막으로 들은 조각의 끝 시각, 들은 가장 먼 자모 위치)
        self.check_end: tuple[int, float] | None = None  # 다음 조각으로 확인할 새 줄, 그 줄로 넘어간 조각의 끝 시각
        self.suspect: set[int] = set()   # 겹치는 다음 조각에 없던 줄 (힌트를 베낀 것으로 봄)
        self.back_cands: list[tuple[int, float]] = []    # 앞 줄로 돌아갈 후보 (위치, 소리 끝 시각)
        self.clock = 0.0              # 마지막 인식 글자의 소리 끝 시각
        self.at: float | None = None  # 마지막으로 위치를 확인한 소리 시각
        self.stale = 0                # 마지막으로 위치를 확인한 뒤 지난 인식 횟수 (빈 결과 포함)
        self.pos = 0
        self.last_score = 100.0       # 마지막으로 위치를 확인한(옮기거나 머문) 점수 (confidence 계산용). 시작 줄은 믿음
        self.pending: list[tuple[int, float]] = []   # 큰 이동 후보 (위치, 소리 끝 시각), 나온 순서
        self.said: deque[tuple[float, str]] = deque(maxlen=16)   # 최근 인식 자모 (소리 끝 시각, 자모): 먼 이동 근거
        if start_id is not None:
            self.jump_to(start_id)
        self.miss = 0

    @property
    def current(self) -> Cue:
        return self.items[self.pos]

    @property
    def shown(self) -> Cue:
        """화면에 보일 줄: 보통은 추적 위치(current). 힌트 베끼기가 이어지는 동안(echo_pace)은 말 빠르기로 짐작한 줄,
        지금 줄을 다 말했을 시각이 지났으면(lead_pace) 다음 줄."""
        return self.items[self.pos + self.led if self.guess is None else self.guess]

    @property
    def leading(self) -> bool:
        """화면 줄이 앞당긴 줄(lead_pace)인가."""
        return self.led and self.guess is None

    @property
    def heard_confidence(self) -> float:
        """추적 위치(current)를 믿을 만한 정도 0~1: 마지막으로 위치를 확인한 점수. 약하게 맞아서 옮겼거나(UNSURE_SCORE 미만),
        지금 줄이 힌트를 베낀 것으로 의심되거나, 큰 이동 후보가 기다리는 중이면 UNSURE_CONF 이하."""
        if self.last_score < UNSURE_SCORE or self.pos in self.suspect or self.pending:
            return min(UNSURE_CONF, self.last_score / 100)
        return self.last_score / 100

    @property
    def confidence(self) -> float:
        """화면 줄(shown)을 믿을 만한 정도 0~1: 보통은 추적 위치의 것. 화면 줄이 짐작한 줄(echo_pace · lead_pace)이면
        UNSURE_CONF 이하 (화면 '불확실', 자동 송출 멈춤)."""
        return min(UNSURE_CONF, self.heard_confidence) if self.guess is not None or self.led else self.heard_confidence

    @property
    def lost(self) -> bool:
        return self.miss >= self.lost_after

    def jump_to(self, cue_id: int) -> bool:
        """위치 맞추기 (오퍼레이터가 지정). 추적 대상이 아닌 큐면 그 앞의 추적 큐로."""
        idx = self.jump_idx.get(cue_id)
        if idx is None:
            return False
        self.pos, self.miss, self.pending, self.stale, self.at = idx, 0, [], 0, self.clock
        self.last_score = 100.0       # 오퍼레이터가 맞춘 위치는 믿음
        self.gaps.clear()             # 오퍼레이터가 맞췄으므로 그 전 끊김으로 따라잡지 않음
        self.check_end, self.back_cands = None, []
        self.suspect.clear()          # 오퍼레이터가 맞춘 위치부터 새로 판단
        self.echo_run, self.guess = 0, None
        self.led, self.lead_at = False, None      # 맞춘 줄을 실제로 들은 뒤부터 다시 앞당김
        self._forget_from(self.starts[idx])   # 맞춘 줄부터 다시 말하는 것은 반복이 아님
        return True

    def _lost_ranges(self, scene_limit: int, window: int) -> list[int]:
        """놓친 상태에서 다시 찾을 범위의 끝 (위치별). 같은 장면 + 다음 장면까지, 장면 정보가 없으면 window 큐."""
        n = len(self.items)
        if scene_limit and all(c.scene for c in self.items):
            scenes = list(dict.fromkeys(c.scene for c in self.items))
            last = {c.scene: i for i, c in enumerate(self.items)}   # 장면마다 마지막 큐
            nxt = {sc: scenes[min(k + 1, len(scenes) - 1)] for k, sc in enumerate(scenes)}
            return [last[nxt[c.scene]] + 1 for c in self.items]
        if window:
            return [min(n, i + window + 1) for i in range(n)]
        return [n] * n

    def hint_cues(self, n_next: int = 3) -> list[Cue]:
        """대본 힌트: 현재 큐 + 다음 n 큐 + 지나간 hint_back 큐. 놓친 상태에서는 힌트에 묶이지 않게 비운다.
        지나간 줄은 가까운 것부터 맨 뒤에 둔다 (구문 힌트 개수 제한에 걸리면 지나간 줄부터 빠짐)."""
        if self.lost:
            return []
        back = self.items[max(0, self.pos - self.hint_back):self.pos]
        return self.items[self.pos:self.pos + 1 + n_next] + back[::-1]

    def _search(self, t: str, lo: int, hi: int) -> tuple[int, float, tuple[int, int]]:
        """(현재 위치가 될 큐, 점수, 대본 글자열에서 맞은 구간 [시작, 끝))."""
        a = self.starts[lo]
        b = self.starts[hi] if hi < len(self.items) else len(self.text)
        al = fuzz.partial_ratio_alignment(t, self.text[a:b])
        start, end = al.dest_start, al.dest_end
        if self.anchor == "mid":
            at = a + (al.dest_start + al.dest_end) // 2
        else:   # 맞은 구간의 끝 = 배우가 방금 말한 곳 (한 조각에 큐가 여러 개일 때 덜 늦음)
            if self.anchor == "matched":   # 구간 안에서 실제로 같은 글자만 (우연히 같은 낱자는 빼고)
                ops = [op for op in Levenshtein.opcodes(t, self.text[a + al.dest_start:a + al.dest_end])
                       if op.tag == "equal" and op.dest_end - op.dest_start >= 3]
                if ops:
                    start, end = al.dest_start + ops[0].dest_start, al.dest_start + ops[-1].dest_end
            at = a + max(al.dest_start, end - 1)
        return bisect_right(self.starts, at) - 1, al.score, (a + start, a + max(start + 1, end))

    def _sooner_than(self, idx: int, pace: float) -> bool:
        """마지막 확인 뒤 지난 시간이, 지금 줄 다음 ~ idx 앞 줄을 pace(음절/초)로 말하는 시간보다 짧나 (pace 0 이면 늘 참)."""
        if not pace:
            return True
        if self.at is None:
            return False
        return self.clock - self.at < (self.syl[idx] - self.syl[self.pos + 1]) / pace

    def _too_fast(self, idx: int) -> bool:
        """현재 위치 → idx 사이 대사를, 마지막 확인 뒤 지난 시간 동안 사람이 다 말할 수 없었나."""
        if not self.pace or self.at is None or idx <= self.pos + 1:
            return False
        need = (self.syl[idx] - self.syl[self.pos + 1]) / self.pace
        return self.clock - self.at < need

    def update(self, text: str, end: float | None = None, start: float | None = None,
               loud: bool | None = None, raw: str | None = None) -> Step:
        """인식 글자 하나를 반영 (_update). 들은 말이면 글자 자모 수(size)와, 머묾 · 이동 · 안 맞음이면 근처 대본으로
        설명 안 되는 가장 긴 구간(extra)을 Step 에 채운다 (힌트를 통째로 베낀 조각 · 짧은 감탄사는 skip 이라 0).
        raw = 걸러내기(너무 빠름 · 직전과 같음) 전 인식 글자. 걸러져 text 가 비어도 힌트 베끼기인지 보는 데 쓴다 (echo_pace)."""
        step = self._update(text, end, start, loud)
        if step.heard:
            step.size = len(self._last_t)
            if self.extra_check and step.status in ("stay", "move", "miss"):
                step.extra = self._extra(self._last_t)
        if self.echo_pace:
            if self.at != self._said_from:        # 위치를 새로 확인했으면 그때부터 다시 셈
                self._said_from, self.loud_said = self.at, 0.0
            if not step.heard and loud:
                self.loud_said += self._dt
            self._pace_guess(step, text if raw is None else raw)
        return step

    def _pace_guess(self, step: Step, raw: str):
        """힌트 베끼기가 이어지면 화면 줄만 말 빠르기로 앞으로 (echo_pace). 울림이 큰 곳에서 chirp 가 힌트 줄을 통째로 베껴
        내면(너무 빠름으로 걸러짐) 추적 위치가 멈춰 화면이 수십 초 늦었다. 들은 말이 오면(맞음 · 안 맞음 · 먼 후보) 짐작을 버린다.
        추적 위치 · Step 은 안 바꾸므로 이탈 감지 · 다음 맞춤은 그대로이고, 짐작한 줄은 불확실로 보낸다 (자동 송출 안 함)."""
        if step.heard or not self.chunked:
            self.echo_run, self.guess = 0, None
            return
        if not self._is_echo(to_jamo(raw)):
            return
        self.echo_run += 1
        if self.echo_run < self.echo_after:
            return
        if self.echo_loud:
            said = self.loud_said
        else:
            said = 0.0 if self.at is None else self.clock - self.at
        budget, k = self.echo_pace * said, self.pos
        # 대사만 (노래는 빠르기가 달라서 안 봄), 장면 · 음향 · 암전을 넘지 않음. 지금 줄 ~ k 줄을 다 말할 시간이 지났으면 k + 1 줄
        while (k + 1 < len(self.items) and k + 1 - self.pos <= self.echo_max and k not in self.breaks
               and self.items[k].type == "dialogue" and self.items[k + 1].type == "dialogue"
               and self.syl[k + 1] - self.syl[self.pos] <= budget):
            k += 1
        self.guess = k if k > self.pos else None

    def _plan_lead(self, moved: bool, span: tuple[int, int] | None):
        """위치를 확인할 때마다: 지금 줄의 남은 글자를 lead_pace 로 다 말할 소리 시각을 적어 둔다. 노래 · 대사를 가리지 않고,
        장면이 바뀌거나 음향 · 암전 · 안내 큐가 있는 곳은 안 넘는다. 같은 줄을 또 확인한 것이면 앞당긴 화면 줄을 되돌리지 않는다."""
        if moved:
            self.led = False
        self.lead_at = None
        if self.chunked and self.pos + 1 < len(self.items) and self.pos not in self.breaks:
            left = self.starts[self.pos + 1] - (span[1] if span else self.starts[self.pos])
            self.lead_at = self.clock + max(0, left) / (SYL_JAMO * self.lead_pace)

    def lead(self, now: float) -> bool:
        """소리 시각 now 까지 지금 줄을 다 말했을 것 같으면 화면 줄(shown)만 다음 줄로 (파이프라인이 1초마다 부름). 옮겼으면 True.
        지금 줄이 불확실하면 안 옮긴다: 자동 송출은 그 줄이 확실해질 때 보내는데, 먼저 옮기면 그 줄이 관객에게 안 나간다."""
        if self.led or self.lead_at is None or now < self.lead_at or self.confidence <= UNSURE_CONF:
            return False
        self.led = True
        return True

    def _is_echo(self, t: str) -> bool:
        """근처 줄(지나간 줄 ~ 다음 줄) 원문이 두 줄 넘게 통째로 들어 있고 그 밖의 글자가 ECHO_REST 자모 이하 (힌트 베끼기)."""
        lo, hi = max(0, self.pos - self.hint_back - 1), min(len(self.items), self.pos + 5)
        lines = [c.jamo for c in self.items[lo:hi] if len(c.jamo) >= self.min_jamo and c.jamo in t]
        if len(lines) < 2:
            return False
        for j in lines:
            t = t.replace(j, "")
        return len(t) <= ECHO_REST

    def _extra(self, t: str) -> int:
        """t 중 지금 위치 근처 대본(앞 3줄 ~ 뒤 3줄)에서 맞은 자리 주변으로 설명 안 되는 가장 긴 이어진 구간의 자모 수.
        창 전체와 비교하면 근처 여러 줄의 낱말 조각이 우연히 맞아 애드리브도 설명되는 것처럼 보여서, 맞은 자리 주변만 본다."""
        if not t:
            return 0
        n = len(self.items)
        lo, hi = max(0, self.pos - 3), min(n, self.pos + 4)
        w = self.text[self.starts[lo]:self.starts[hi] if hi < n else len(self.text)]
        al = fuzz.partial_ratio_alignment(t, w)
        half = len(t) // 2
        hit = _blocks(t, w[max(0, al.dest_start - half):al.dest_end + half])
        longest = run = 0
        for i in range(len(t)):
            run = 0 if i in hit else run + 1
            longest = max(longest, run)
        return longest

    def _update(self, text: str, end: float | None = None, start: float | None = None,
                loud: bool | None = None) -> Step:
        """인식 글자 하나를 반영. end / start = 그 조각 소리의 끝 / 시작 시각 (초). end 를 안 주면 한 번에 1초씩
        흐른 것으로 본다. start 를 안 주면 앞 결과와 소리가 겹치지 않는 것으로 본다 (대사 입력 · 스트리밍 · 시험처럼
        결과 하나가 따로 들은 말일 때). 겹쳐 보내는 조각 방식은 파이프라인이 조각 시작 시각을 넘긴다.
        loud = 그 조각 소리가 컸나 (말소리 크기). 빈 결과가 인식 끊김인지 배우가 쉰 것인지 가르는 데 쓴다."""
        end = self.clock + 1.0 if end is None else end
        self.chunk_start = end if start is None else start
        self.chunked = start is not None and start < end
        dt, self.clock = max(0.0, end - self.clock), end
        self._dt = dt
        self.ends.append(end)
        if self.pending_sec:   # 오래된 큰 이동 후보는 버린다 (한참 뒤 엉뚱한 말 한 번으로 튀지 않게)
            window = self.pending_window
            self.pending = [p for p in self.pending if end - p[1] <= window]
            self.back_cands = [p for p in self.back_cands if end - p[1] <= self.pending_sec]   # 반복 후보는 그대로 9초
            # (같이 늘리면 whisper 가 한 줄에 오래 머물 때 오래된 후보로 잘못된 반복 알림이 났음)
        t, dumped = to_jamo(text), False
        if self.echo_filter:
            t, dumped = self._strip_echo(t)
        self._last_t = t
        if dumped:
            self.stale += 1
            return Step("skip", self.current)   # 힌트를 통째로 베낌: 들은 말로 쓰지 않음
        self._check_new_line(t)
        if len(t) < self.min_jamo and self._next_line_head(t):
            self.recent.append(t)
            self.said.append((end, t))
            return self._move(self.pos + 1, 100.0, self.items[self.pos + 1], None)
        if len(t) < self.min_jamo:
            self.stale += 1
            self.gaps.append((end, dt, loud))
            return Step("skip", self.current)
        self.stale += 1
        self.recent.append(t)
        self.said.append((end, t))
        far = max([self.pos] + [p[0] for p in self.pending])
        lo = max(0, self.pos - self.back)
        near_hi = min(len(self.items), far + self.ahead + self.widen * (self.stale - 1) + 1)
        if self.lost:   # 공연은 대체로 앞으로 가므로 현재 위치 조금 앞부터 끝까지
            idx, score, span = -1, 0.0, None
            if self.near_first:   # 반복 후렴 · 같은 대사가 있으면 가까운 쪽을 먼저
                idx, score, span = self._search(t, lo, near_hi)
            if score < self.accept:
                idx, score, span = self._search(t, lo, max(near_hi, self.lost_hi[self.pos]))
        else:
            idx, score, span = self._search(t, lo, near_hi)
        if self.prefer_near and not 0 <= idx - self.pos <= self.small_step:
            n_idx, n_score, n_span = self._search(t, self.pos, min(len(self.items), self.pos + self.small_step + 1))
            if n_score >= score:      # 가까운 곳도 똑같이 맞음 (같은 대사가 두 번) → 가까운 쪽
                idx, score, span = n_idx, n_score, n_span
        cand = self.items[idx]
        if score < self.accept:
            if self.filler_syl and len({ch for ch in text if "가" <= ch <= "힣"}) < self.filler_syl:
                self.stale += 1               # 짧은 감탄사("뭐? 응. 뭐?"): 대본에 없어도 이탈 근거로 쓰지 않음
                return Step("skip", self.current)
            self.miss += 1
            return Step("lost" if self.lost else "miss", self.current, score, cand)

        self.miss = 0
        d = idx - self.pos
        fast = self._too_fast(idx)
        short = (self.short_skip and d >= 2 and len(t) < self.short_skip and self._unheard_between(idx)
                 and self._sooner_than(idx, self.short_pace)) or self._hint_copy(t, idx, d)
        self._t = t
        if d < 0 and self._reheard(t, span):   # 앞 줄을 새 소리에서 다시 말함: 반복 (확인 한 번으로)
            return self._move(idx, score, cand, span, again=True)
        if 0 <= d <= self.small_step and not short:   # 자연스러운 진행
            return self._move(idx, score, cand, span)
        # 큰 이동(뒤로 가거나 많이 건너뜀): 대기 후보와 같은 곳이거나 그 바로 뒤로 이어지면 인정.
        # 말할 수 없는 빠르기로 건너뛰면 한 번 더. 멀리 앞으로는 따라잡기일 때만
        self.pending = [p for p in self.pending if -1 <= idx - p[0] <= self.small_step + 1] + [(idx, end)]
        if d < 0:                       # 앞 줄로 돌아갈 후보는 따로 기억 (반복 확인, repeat_confirm)
            self.back_cands.append((idx, end))
        if self.far and d > self.far and not self._caught_up(idx):
            return Step("pending", self.current, score, cand)
        if (d > 0 and not fast and not short and score >= self.strong and len(t) >= self.strong_jamo) \
                or len(self.pending) >= self.confirm + fast:   # 긴 문장이 확실히 맞음 / 확인됨
            return self._move(idx, score, cand, span)
        return Step("pending", self.current, score, cand)

    def _next_line_head(self, t: str) -> bool:
        """짧은 조각(한 낱말)이 다음 줄 첫머리와 똑같고, 바로 앞 인식 글자에 지금 줄 끝이 들어 있나."""
        if not self.prefix_jamo or len(t) < self.prefix_jamo or self.pos + 1 >= len(self.items):
            return False
        cur, nxt = self.items[self.pos], self.items[self.pos + 1]
        tail = cur.jamo[-8:]
        return (nxt.jamo.startswith(t) and t not in cur.jamo[-len(t) - 8:] and bool(self.recent)
                and fuzz.partial_ratio(tail, self.recent[-1]) >= 80)

    def _hint_copy(self, t: str, idx: int, d: int) -> bool:
        """인식 글자가 2줄 넘게 앞 줄(idx) 원문 하나뿐이고(다른 글자는 prefix_jamo 자모 이하), 건너뛸 줄 중 최근 인식 글자로
        못 들은 가사가 있나 (copy_skip). 노래를 잘 못 알아들으면 힌트에 든 짧은 다음 대사를 그대로 적어 내서 앞서 갔다.
        못 들은 사이 대사는 short_skip 이 빠르기까지 보고 판단한다."""
        c = self.items[idx]
        if (not self.copy_skip or d < 2 or c.jamo not in t or len(t) > len(c.jamo) + self.prefix_jamo
                or (self.copy_jamo and len(c.jamo) > self.copy_jamo)):
            return False
        texts = list(self.recent)[:-1]       # 이번 글자는 빼고
        return any(b.type == "lyric" and len(b.jamo) >= self.min_jamo and _covered(b.jamo, texts) < HEARD_PART
                   for b in self.items[self.pos + 1:idx])

    def _unheard_between(self, idx: int) -> bool:
        """지금 줄과 idx 사이에 최근 인식 글자에 없는 대사가 있나 (그 줄들을 건너뛰게 됨)."""
        got = "".join(self.recent)
        return any(len(c.jamo) >= self.min_jamo and fuzz.partial_ratio(c.jamo, got) < self.heard_score
                   for c in self.items[self.pos + 1:idx] if c.type == "dialogue")

    def _caught_up(self, idx: int) -> bool:
        """멀리 앞(idx)으로 가도 되나: 지나칠 대사 중 못 들은 것을 배우가 인식 글자가 없던 동안 다 말할 수 있었고,
        그 근처 대본을 들었다."""
        jamo, lines = self._heard_near(idx)
        if jamo >= self.far_jamo and self.far_lines and lines > self.far_lines:
            return True
        if jamo < self.far_jamo * self.quiet_part:
            return False
        texts = self._texts(-1.0 if self.at is None else self.at)   # 마지막으로 위치를 확인한 뒤 들은 말
        unheard = sum(self.syl[i + 1] - self.syl[i] for i in range(self.pos + 1, idx)
                      if _covered(self.items[i].jamo, texts) < HEARD_PART)
        need = unheard / self.pace if self.pace else 0.0
        return self.quiet >= need

    @property
    def pending_window(self) -> float:
        """큰 이동 후보 · 따라잡기 근거를 보는 시간(초): pending_sec, 결과가 드물면(whisper 3초마다) 결과 pending_results 개 분량."""
        if not self.pending_sec or not self.pending_results or len(self.ends) < 3:
            return self.pending_sec
        ends = list(self.ends)
        gaps = sorted(b - a for a, b in zip(ends, ends[1:]) if b > a)
        return max(self.pending_sec, self.pending_results * gaps[len(gaps) // 2]) if gaps else self.pending_sec

    @property
    def quiet(self) -> float:
        """최근 quiet_sec 초 동안 인식 글자가 없던 시간 (초)."""
        return sum(dt for e, dt, _ in self.gaps if self.clock - e < self.quiet_sec)

    def _texts(self, since: float) -> list[str]:
        """since 초 뒤에 끝난 인식 자모 (같은 글자는 한 번)."""
        return list(dict.fromkeys(t for e, t in self.said if e > since))

    def _heard_near(self, idx: int) -> tuple[int, int]:
        """큰 이동 후보 근처(바로 앞 대사들 ~ 바로 다음)에서 최근 pending_sec 초 인식 글자로 들은 대사들의 (자모 수 합, 줄 수).
        한 줄이 조각(3초) 경계에 걸려 나뉘어 들려도(그 조각은 다른 곳에 맞거나 안 맞음) 맞은 부분을 합쳐 보고,
        같은 한마디를 여러 번 들어도 한 줄로만 센다."""
        texts = self._texts(self.clock - self.pending_window if self.pending_sec else -1.0)
        lo = max(self.pos + self.small_step + 1, idx - self.small_step)
        heard = [c for c in self.items[lo:idx + 2] if len(c.jamo) >= self.min_jamo and _covered(c.jamo, texts) >= HEARD_PART]
        return sum(len(c.jamo) for c in heard), len(heard)

    def _move(self, idx: int, score: float, cand: Cue, span: tuple[int, int] | None = None, again: bool = False) -> Step:
        prev, since = self.pos, self.at
        again = again or (idx < prev and idx in self.heard) or self._repeat_confirmed(span, prev)
        if again:
            self.back_cands = []
            if span is not None:          # 되돌아간 줄부터 다시 처음 듣는 것으로
                self._forget_from(self.starts[min(idx, bisect_right(self.starts, span[0]) - 1)])
        self._mark_seen(span, again)
        if span is not None:
            for s, e in self._blocks(self._t, span):
                for i in range(s, e):
                    self.first_heard[i] = min(self.first_heard[i], self.clock)
        if idx != prev:
            self.suspect.discard(idx)          # 다시 그 줄로 왔으면 새 근거로 다시 판단 (반복으로 되돌아온 줄 등)
        new_line = idx > prev and idx not in self.heard
        self.pos, self.pending, self.stale, self.at = idx, [], 0, self.clock
        self.last_score = score
        if self.lead_pace:
            self._plan_lead(idx != prev, span)
        if idx - prev > self.far:     # 따라잡았으면 그 끊김은 다 썼음
            self.gaps.clear()
        skipped = []
        if self.end_check and idx > prev and prev in self.suspect and self.items[prev].type == "dialogue":
            skipped.append(self.items[prev])  # 지금 줄로 넘어온 근거가 힌트 베끼기였음: 그 줄도 안 들린 것
        got = "".join(self.recent)
        for i in range(prev + 1, idx):        # 지나친 큐: 최근 인식 글자에 비슷한 부분이 있으면 들은 것으로
            c = self.items[i]
            if len(c.jamo) < self.min_jamo:   # 너무 짧은 큐는 판단 안 함
                continue
            if i not in self.suspect and fuzz.partial_ratio(c.jamo, got) >= self.heard_score:
                if idx - prev <= self.small_step:   # 크게 건너뛴 이동은 잘못 튄 것일 수 있어 지나친 큐를 기억하지 않음
                    self.heard.add(i)
            elif c.type == "dialogue":
                skipped.append(c)
        if skipped and self.dropout_guard and self._dropout_covers(skipped, since):
            skipped = []                      # 인식이 비어 있던 동안 말했을 수 있음: 누락으로 안 셈
        passed = ()
        if 1 < idx - prev <= self.small_step:   # 자연스러운 진행에서 화면에 안 뜨고 지나간 줄 (지나간 줄)
            gone, texts = {c.id for c in skipped}, list(self.recent)
            # 대사는 줄 자모의 HEARD_PART 넘게 들었어야 함 (앞 줄과 같은 낱말만 겹쳐도 heard_score 는 넘음).
            # 가사는 노래 인식이 약해서, 아주 짧은 줄은 판단할 수 없어서 누락 근거만 없으면 넣는다
            passed = tuple(c for c in self.items[prev + 1:idx] if c.id not in gone and (
                c.type != "dialogue" or len(c.jamo) < self.min_jamo or _covered(c.jamo, texts) >= HEARD_PART))
        self.heard.add(idx)
        if self.end_check and new_line:
            self.check_end = (idx, self.clock)
        head = max(0, span[0] - self.starts[idx]) if span else 0
        return Step("move" if idx != prev else "stay", self.current, score, cand, tuple(skipped), again, passed, head)

    def _check_new_line(self, t: str):
        """지난번에 새로 넘어간 줄을, 소리가 겹치는 이번 조각 글자로 확인한다 (end_check). 빈 결과면 다음 조각까지 기다리고,
        이번 조각이 그 조각과 END_OVERLAP 초 넘게 겹치지 않으면 판단하지 않는다."""
        if self.check_end is None:
            return
        line, at = self.check_end
        if self.chunk_start > at - END_OVERLAP + 1e-6:   # 그 조각과 조금만 겹치면 그 줄이 이미 지나갔을 수 있음
            self.check_end = None
            return
        if len(t) < self.min_jamo:
            return
        self.check_end = None
        if fuzz.partial_ratio(self.items[line].jamo, t) < self.heard_score:
            self.suspect.add(line)
            self.heard.discard(line)

    def _dropout_covers(self, skipped: list[Cue], since: float | None) -> bool:
        """안 들린 대사를, since(마지막으로 위치를 확인한 때) 뒤 인식 글자가 없던 시간 동안 사람이 다 말할 수 있었나
        (pace 음절/초). 위치를 한 번도 확인하기 전(공연 시작 전 무음)은 보지 않는다."""
        if not self.pace or since is None:
            return False
        syl = sum(syllables(c.spoken) for c in skipped)
        quiet = sum(dt for e, dt, loud in self.gaps if e > since and loud)
        return quiet >= syl / self.pace

    def _reversed_lines(self, t: str) -> list[int]:
        """근처 대사(지나간 줄 ~ 다음 줄) 중 원문 그대로(자모가 통째로) 들어 있는 줄을 글자 속 순서대로. 대본을 거슬러 가는
        곳이 없으면 빈 목록."""
        lo, hi = max(0, self.pos - self.hint_back - 1), min(len(self.items), self.pos + 5)
        found = sorted((t.find(c.jamo), i) for i, c in enumerate(self.items[lo:hi], lo)
                       if len(c.jamo) >= self.min_jamo and c.jamo in t)
        lines = [i for _, i in found]
        return lines if any(b < a for a, b in zip(lines, lines[1:])) else []

    def _strip_echo(self, t: str) -> tuple[str, bool]:
        """힌트 베끼기 거르기 (echo_filter). 근처 대사가 원문 그대로 대본을 거슬러 가는 순서로 들어 있으면 힌트를 이어 붙여
        베낀 것으로 보고, 먼저 아직 안 온 줄(지금 줄 뒤)의 원문을 지운다 (진짜 말에 다음 대사 힌트가 붙어 나온 경우는
        진짜 말만 남음). 남은 글자에도 원문 두 줄 넘게 거꾸로 들어 있으면 통째로 베낀 것: (글자, True).
        예: 지금 줄 56 에서 56 · 55 · 53번 원문이 힌트 순서대로 나옴 → 통째로 버림
            지금 줄 28 에서 29 · 30 · 27번 원문 순서로 나옴 (27번으로 되돌아감) → 29 · 30 을 지우고 27 만 남김"""
        if len(t) < 2 * self.min_jamo:
            return t, False
        lines = self._reversed_lines(t)
        if not lines:
            return t, False
        for i in lines:
            if i > self.pos:
                t = t.replace(self.items[i].jamo, "")
        return t, len(self._reversed_lines(t)) >= 2

    def _repeat_confirmed(self, span: tuple[int, int] | None, prev: int) -> bool:
        """앞 줄로 돌아갈 후보가 있는데, 이번 말이 그 앞 줄에서 시작해 지금 줄로 이어지거나 지금 줄을 처음부터 다시 한다
        (지금 줄을 마지막으로 들은 조각과 소리가 안 겹치는 조각에서)."""
        if not self.repeat_confirm or span is None or prev not in self.seen:
            return False
        cands = [p for p, _ in self.back_cands if p < prev and self.items[p].type == "dialogue" and p in self.heard]
        if not cands:
            return False
        first, last_end, far = self.seen[prev]
        if self.chunk_start < last_end - 1e-6:
            return False
        line = bisect_right(self.starts, span[0]) - 1
        if min(cands) <= line < prev:        # 앞 줄에서 시작해 지금 줄로 이어짐
            # 돌아갈 줄을 지금 줄보다 먼저 들었어야 함. 두 줄을 한 조각에서 처음 같이 들었으면 힌트를 베껴 앞질러 간 것일
            # 수 있다 (노래 끝에 다음 대사 두 줄이 붙어 나온 뒤 배우가 그 두 줄을 차례로 말함: 잘못된 반복 알림)
            return span[1] > self.starts[prev] and any(self.seen.get(p, (0.0,))[0] < first for p in cands)
        # 지금 줄을 처음부터 다시: 긴 줄의 앞부분만 다시 들릴 때만. 짧은 줄은 한 조각에 통째로 들어가서, 늦게 인식된
        # 같은 말이나 힌트를 베낀 글자도 '다시 함'처럼 보인다 (원본 녹음 잘못된 반복 알림)
        c = self.items[prev]
        n = len(c.jamo)
        head = span[0] - self.starts[prev]
        return (line == prev and c.type == "dialogue" and n >= RESTART_JAMO and head <= 0.25 * n
                and span[1] - self.starts[prev] <= 0.7 * n and far >= 0.6 * n)

    def _blocks(self, t: str, span: tuple[int, int]) -> list[tuple[int, int]]:
        """맞은 구간 안에서 인식 글자와 실제로 같은(3자모 넘게 이어진) 부분의 대본 위치 [시작, 끝) 목록."""
        a, b = span
        return [(a + op.dest_start, a + op.dest_end) for op in Levenshtein.opcodes(t, self.text[a:b])
                if op.tag == "equal" and op.dest_end - op.dest_start >= 3]

    def _forget_from(self, at: int):
        for i in range(at, len(self.text)):
            self.first_heard[i] = float("inf")

    def _reheard(self, t: str, span: tuple[int, int] | None) -> bool:
        """이번 말이 지금 줄보다 앞 줄(들었던 대사)의 글자를 '다시' 했나 (reheard): 맞은 글자 중, 이 조각이 시작하기
        reheard_gap 초 넘게 전에 끝난 조각에서 이미 들은 앞 줄 글자가 reheard 자모 넘음. 같은 소리를 겹치는 조각이 다시
        알아들은 것은 조각 끝이 이 조각 시작보다 늦어서 안 셈. 노래 중이거나 결과가 드물면(whisper) 안 봄."""
        if not self.reheard or not self.chunked or span is None or self.items[self.pos].type != "dialogue":
            return False
        if self.reheard_max_gap and len(self.ends) >= 3:
            ends = list(self.ends)
            gaps = sorted(b - a for a, b in zip(ends, ends[1:]) if b > a)
            if gaps and gaps[len(gaps) // 2] > self.reheard_max_gap:
                return False
        n = 0
        for s, e in self._blocks(t, span):
            for i in range(s, e):
                if self.first_heard[i] <= self.chunk_start - self.reheard_gap + 1e-6:
                    k = bisect_right(self.starts, i) - 1
                    if k < self.pos and k in self.heard and k not in self.suspect and self.items[k].type == "dialogue":
                        n += 1
        return n >= self.reheard

    def _mark_seen(self, span: tuple[int, int] | None, restart: bool):
        """맞은 구간이 걸친 줄마다 처음 · 마지막으로 들은 조각의 끝 시각과 가장 먼 위치를 적는다. 반복이면 그 줄부터 새로 센다."""
        if span is None:
            return
        first = bisect_right(self.starts, span[0]) - 1
        last = bisect_right(self.starts, span[1] - 1) - 1
        if restart:
            for i in [k for k in self.seen if k >= first]:
                del self.seen[i]
        for i in range(first, last + 1):
            far = min(span[1], self.starts[i] + len(self.items[i].jamo)) - self.starts[i]
            first_end, _, old = self.seen.get(i, (self.clock, 0.0, 0))
            self.seen[i] = (first_end, self.clock, max(old, far))


def _blocks(a: str, b: str) -> set[int]:
    """a 의 자리 중 b 와 HEARD_BLOCK 자모 넘게 이어서 같은 곳."""
    hit: set[int] = set()
    for op in Indel.opcodes(a, b):
        if op.tag == "equal" and op.src_end - op.src_start >= HEARD_BLOCK:
            hit.update(range(op.src_start, op.src_end))
    return hit


def _covered(jamo: str, texts: list[str]) -> float:
    """대사 자모 중 인식 글자 어느 하나와 HEARD_BLOCK 자모 넘게 이어서 같은 부분의 비율."""
    hit: set[int] = set()
    for t in texts:
        hit |= _blocks(jamo, t)
    return len(hit) / len(jamo)


def parse_settings(text: str, cls: type | None = None) -> dict:
    """'ahead=12, lost_window=20' → Aligner 설정 (.env 의 HELPER_ALIGN). cls 를 주면 그 클래스 설정
    (DeviationDetector 면 HELPER_DETECT). 모르는 이름은 오류 (오타 방지). 참 · 거짓 설정은 1 / 0."""
    cls = cls or Aligner
    defaults = {k: p.default for k, p in inspect.signature(cls.__init__).parameters.items()
                if p.default is not inspect.Parameter.empty and k not in ("track_types", "start_id")}
    what, example = ("추적기", "HELPER_ALIGN=ahead=12,lost_window=20") if cls is Aligner else         ("이탈 감지 설정", "HELPER_DETECT=early_after_sec=0")
    out = {}
    for kv in filter(None, (s.strip() for s in text.split(","))):
        k, sep, v = (s.strip() for s in kv.partition("="))
        if not sep or k not in defaults:
            raise ValueError(f"{what} 설정 '{kv}' 를 알 수 없음 (예: {example})")
        d = defaults[k]
        out[k] = (v if isinstance(d, str) else bool(int(float(v))) if isinstance(d, bool)
                  else int(float(v)) if isinstance(d, int) else float(v))
    return out
