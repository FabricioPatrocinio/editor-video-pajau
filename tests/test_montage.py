"""Abertura que prende e final que fecha, sem desobedecer ao pedido."""
from highlights import montage


def item(start, end, **more):
    return {"id": "a", "start": float(start), "end": float(end), "transition": "corte", "chapter": f"c{start}", **more}


def spans(items):
    return [(i["start"], i["end"]) for i in items]


CLEAN = [item(0, 10), item(20, 28), item(40, 50)]
WEAK = {"forte": False, "trecho": 0, "inicio": 4.0, "motivo": "andando"}


def opening(verdict, ranges=(), aspect="9:16", target=45, keep=False, spare=()):
    return montage.open_strong(CLEAN, list(spare), {**WEAK, **verdict}, list(ranges), aspect, target, keep)


def test_abertura_fraca_comeca_mais_tarde_ou_troca():
    assert spans(opening({})[0])[0] == (4, 10)
    assert spans(opening({"forte": True})[0]) == spans(CLEAN)
    assert spans(opening({"trecho": 1, "inicio": 21})[0]) == [(21, 24)] + spans(CLEAN)  # amostra: a luta não sai da ordem
    assert spans(opening({"trecho": 2, "inicio": 44})[0]) == spans(CLEAN)          # não entrega o final
    assert spans(opening({"trecho": 1, "inicio": 21}, keep=True)[0]) == spans(CLEAN)  # pediu ordem da live
    assert spans(opening({}, ranges=[(5, 6, "morte")])[0]) == spans(CLEAN)         # não abre em algo proibido


def test_reserva_abre_e_a_fraca_vira_reserva():
    clean, spare, note = opening({"trecho": 3, "inicio": 60}, target=30, spare=[item(60, 66)])
    assert spans(clean) == [(60, 66), (20, 28), (40, 50)] and spans(spare) == [(0, 10)] and "1:00" in note


def test_video_longo_ganha_uma_amostra_e_mantem_a_ordem():
    clean, _, _ = opening({"trecho": 1, "inicio": 21}, aspect="16:9", target=600)
    assert spans(clean) == [(21, 27)] + spans(CLEAN) and clean[0]["chapter"] == clean[1]["chapter"]
    assert clean[1]["transition"] == "fade_preto"


def ending(verdict, ranges=(), aspect="9:16", target=45, limit=60.0, clean=CLEAN, spare=()):
    return montage.close_strong(clean, list(spare), {"forte": True, "trecho": 2, "fim": 53.0, "motivo": "", **verdict},
                                list(ranges), {"a": limit}, aspect, target, False)[0]


def test_final_deixa_a_cena_acabar():
    assert spans(ending({}))[-1] == (40, 53)
    assert spans(ending({}, limit=51.0))[-1] == (40, 51)                       # não sai do trecho analisado
    assert spans(ending({}, ranges=[(52, 60, "morte")]))[-1] == (40, 50)       # nem entra no que é proibido
    assert spans(ending({}, target=28))[-1] == (40, 52.8)                      # Short: no máximo 10% além
    assert spans(ending({"fim": 47.0}))[-1] == (40, 50)                        # forte: não encurta
    assert spans(ending({"forte": False, "fim": 47.0}))[-1] == (40, 47)


def test_final_melhor_em_outro_trecho():
    assert spans(ending({"forte": False, "trecho": 1, "fim": 28.0})) == [(0, 10), (40, 50), (20, 28)]
    assert spans(ending({"forte": False, "trecho": 1, "fim": 28.0}, aspect="16:9", target=600)) == spans(CLEAN)
    later = ending({"forte": False, "trecho": 3, "fim": 66.0}, aspect="16:9", target=600, spare=[item(60, 66)], limit=70.0)
    assert spans(later) == spans(CLEAN) + [(60, 66)]


def test_janelas_baratas_quando_nao_precisa_olhar_tudo():
    long = [item(0, 100), item(200, 300), item(400, 500)]
    seen = montage.windows(long, [item(600, 660)], {"a": 503.0}, False, lambda a, b: [50.0])
    assert [w["papel"] for w in seen] == ["abertura", "meio", "reserva", "final"]
    assert (seen[1]["de"], seen[1]["ate"]) == (248, 254) and (seen[-1]["de"], seen[-1]["ate"]) == (493, 503)
    assert sum(w["ate"] - w["de"] for w in seen) < 40
    full = montage.windows(CLEAN, [], {"a": 60.0}, True)
    assert [(w["de"], w["ate"]) for w in full] == [(0, 10), (20, 28), (40, 55)]
    alone = montage.windows([item(0, 30)], [], {"a": 30.0}, False)
    assert [w["papel"] for w in alone] == ["abertura", "final"]
