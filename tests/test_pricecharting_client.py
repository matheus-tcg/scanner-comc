"""PriceCharting (offline): parse de preço por grade, busca, guardas de match e
graded_reference ponta a ponta (vendas = referência; coluna exata = só informação)."""
import datetime as dt
from pathlib import Path

from comc_scanner import pricecharting_client as pc
from comc_scanner.grading import parse_grade

FIX = Path(__file__).parent / "fixtures"
PRODUCT = (FIX / "pc_product_charizard_ex_151.html").read_text(encoding="utf-8")
SEARCH = (FIX / "pc_search_charizard_ex_151.html").read_text(encoding="utf-8")
BASE = (FIX / "pc_product_charizard_base_4.html").read_text(encoding="utf-8")


def test_parse_grade_prices_from_real_product_page():
    prices = pc.parse_grade_prices(PRODUCT)
    assert prices["PSA 10"] == 125.65
    assert prices["CGC 10 PRISTINE"] == 55.0
    assert prices["BGS 10"] == 163.0
    assert prices["GRADE 9"] == 21.95  # bucket genérico (todas as certificadoras)
    assert prices["RAW"] == 8.05


def test_parse_grade_prices_from_base_set_page():
    prices = pc.parse_grade_prices(BASE)
    assert prices["PSA 10"] == 13156.09 and prices["BGS 10"] == 17103.0
    assert prices["BGS 10 BLACK"] == 85515.0 and prices["CGC 10 PRISTINE"] == 20800.0
    assert prices["CGC 10"] == 4597.84 and prices["GRADE 8"] == 1160.22
    assert "ACE 10" not in prices  # célula "-"


def test_search_paths_accept_absolute_hrefs_and_dedupe():
    paths = pc.search_card_paths(SEARCH)
    assert paths[0] == "/game/pokemon-scarlet-&-violet-151/charizard-ex-6"
    assert len(paths) == len(set(paths))
    assert any("japanese" in p for p in paths)


def test_choose_path_prefers_english_console_matching_set_and_number():
    paths = pc.search_card_paths(SEARCH)
    assert pc.choose_path(paths, "Charizard ex", "6", "SV: Scarlet & Violet 151") == \
        "/game/pokemon-scarlet-&-violet-151/charizard-ex-6"
    # set diferente -> None (nunca casa cross-set / outra língua)
    assert pc.choose_path(paths, "Charizard ex", "6", "SV: Paldean Fates") is None
    assert pc.choose_path(paths, "Charizard", "6", "SV: Scarlet & Violet 151") is None  # falta 'ex'


def test_console_and_slug_guards():
    p = "/game/pokemon-base-set/charizard-4"
    assert pc.console_matches(p, "Base Set")
    assert not pc.console_matches("/game/pokemon-japanese-base-set/charizard-4", "Base Set")
    assert pc.slug_matches(p, "Charizard", "4/102")
    assert not pc.slug_matches("/game/pokemon-base-set/dark-charizard-4", "Charizard", "4")


def test_graded_reference_end_to_end_with_stubbed_fetch(monkeypatch, tmp_path):
    monkeypatch.setattr(pc, "_today", lambda: dt.date(2026, 9, 2))  # dia da captura
    calls = []

    def fake_fetch(url, cache_dir=None):
        calls.append(url)
        return SEARCH if "search-products" in url else PRODUCT

    monkeypatch.setattr(pc, "fetch_page", fake_fetch)
    args = ("Charizard ex", "6", "SV: Scarlet & Violet 151")
    ref = pc.graded_reference(*args, parse_grade("PSA", "10", ""), cache_dir=str(tmp_path))
    assert isinstance(ref, pc.SalesRef)
    # referência = mediana das vendas "PSA 10"; a coluna PSA 10 ($125.65) vai só como informação
    assert ref.liquidity == "ok" and ref.window_days == 180 and ref.n_sales >= 3
    assert ref.price != 125.65 and ref.column_price == 125.65
    assert ref.label.startswith("vendas PSA 10 (n=")
    assert ref.url.endswith("/game/pokemon-scarlet-&-violet-151/charizard-ex-6")
    assert len(calls) == 2
    ref9 = pc.graded_reference(*args, parse_grade("PSA", "9", ""), cache_dir=str(tmp_path))
    # "Grade 9" é bucket genérico -> nem referência nem informação; vendas "PSA 9" mandam
    assert ref9.liquidity == "ok" and ref9.n_sales >= 3 and ref9.column_price is None
    assert ref9.label.startswith("vendas PSA 9 (n=")
    # BGS 9.5: só 2 vendas, ambas com mais de 365 dias -> None (nunca "Grade 9.5" como proxy)
    assert pc.graded_reference(*args, parse_grade("BGS", "9_5", ""), cache_dir=str(tmp_path)) is None


def test_graded_reference_none_when_search_has_no_match(monkeypatch, tmp_path):
    monkeypatch.setattr(pc, "fetch_page", lambda url, cache_dir=None: SEARCH)
    assert pc.graded_reference("Charizard", "4/102", "Base Set", parse_grade("PSA", "10", ""),
                               cache_dir=str(tmp_path)) is None


def test_cache_dir_is_scoped_to_today(tmp_path):
    d = pc.today_cache_dir(tmp_path)
    assert d.name == pc.today_stamp() and d.parent == tmp_path


def test_product_page_url_resolves_exact_card_page(monkeypatch, tmp_path):
    """Link [referência] das cartas soltas: a página exata da carta no PriceCharting
    (mesmo match nome+número+set dos slabs); sem match → None; nunca inventa URL."""
    from pathlib import Path as _P
    fix = _P(__file__).parent / "fixtures"
    search = (fix / "pc_search_charizard_ex_151.html").read_text(encoding="utf-8")
    product = (fix / "pc_product_charizard_ex_151.html").read_text(encoding="utf-8")
    monkeypatch.setattr(pc, "fetch_page", lambda url, cache_dir=None: search if "search-products" in url else product)
    url = pc.product_page_url("Charizard ex", "006/165", "SV: Scarlet & Violet 151", cache_dir=str(tmp_path))
    assert url == "https://www.pricecharting.com/game/pokemon-scarlet-&-violet-151/charizard-ex-6"
    assert pc.product_page_url("Cartanaoexiste", "999/165", "SV: Scarlet & Violet 151", cache_dir=str(tmp_path)) is None


def test_product_page_url_tolerates_page_without_tables(monkeypatch, tmp_path):
    """Link-only: página casada mas sem tabela de preço/vendas (lançamento recente) ainda é
    um link válido — não é erro de fonte (review PR #32)."""
    from pathlib import Path as _P
    fix = _P(__file__).parent / "fixtures"
    search = (fix / "pc_search_charizard_ex_151.html").read_text(encoding="utf-8")
    bare = "<html><body>" + "layout sem tabelas " * 400 + "</body></html>"
    monkeypatch.setattr(pc, "fetch_page", lambda url, cache_dir=None: search if "search-products" in url else bare)
    assert pc.product_page_url("Charizard ex", "006/165", "SV: Scarlet & Violet 151",
                               cache_dir=str(tmp_path)) == "https://www.pricecharting.com/game/pokemon-scarlet-&-violet-151/charizard-ex-6"


# --- backport do scanner eBay (src/pc_sales.py, 2026-09-03) ---------------------
# Os 8 bugs abaixo foram achados DEPOIS do port COMC -> eBay, corrigidos la e
# verificados por sondagem real do pricecharting.com. Voltam para ca com teste.

def test_black_label_sale_requires_label_context_in_both_word_orders():
    # A regex era assimetrica: protegia "Black Kyurem EX BGS 10" mas lia
    # "BGS 10 Black Kyurem EX" (nota ANTES do nome) como Black Label.
    assert not pc._is_black_label_sale("BGS 10 Black Kyurem EX 154/160 Boundaries Crossed")
    assert not pc._is_black_label_sale("Black Kyurem EX BGS 10 Boundaries Crossed")
    assert pc._is_black_label_sale("Black Kyurem EX BGS 10 Black Label")
    assert pc._is_black_label_sale("Charizard 4/102 BGS 10 Black")
    assert pc._is_black_label_sale("Charizard BGS 10 Black - Base Set")
    assert pc._is_black_label_sale("Charizard Black BGS 10 Base Set")
    sales = [
        {"date": "2026-08-01", "price": 500.0, "title": "BGS 10 Black Kyurem EX 154/160"},
        {"date": "2026-08-02", "price": 520.0, "title": "BGS 10 Black Kyurem EX 154/160 mint"},
        {"date": "2026-08-03", "price": 510.0, "title": "Black Kyurem EX 154 BGS 10"},
        {"date": "2026-08-04", "price": 5000.0, "title": "Black Kyurem EX BGS 10 Black Label"},
    ]
    # DIVERGENCIA DELIBERADA do teste do eBay, que aqui esperava [500, 520, 510]:
    # os dois titulos "BGS 10 Black Kyurem EX ..." sao AMBIGUOS (o "black" tanto pode
    # ser nome quanto etiqueta) e nao entram em cesta nenhuma -- ver
    # test_bgs10_black_followed_by_more_text_is_ambiguous_and_enters_no_basket.
    assert [s["price"] for s in pc.comparable_sales(sales, "BGS", 10.0, "")] == [510.0]
    assert [s["price"] for s in pc.comparable_sales(sales, "BGS", 10.0, "BLACK")] == [5000.0]


def test_foreign_grader_mention_makes_sale_ambiguous():
    # GMA/HGA/AGS/KSA/RCG/CSG faltavam em _ANY_GRADE_RE: o titulo citava DUAS
    # notas mas so uma era vista, e a venda entrava na cesta como se fosse limpa.
    sales = [
        {"date": "2026-08-01", "price": 900.0, "title": "Charizard 4/102 PSA 10"},
        {"date": "2026-08-02", "price": 200.0, "title": "Charizard 4/102 PSA 10 vs GMA 10"},
        {"date": "2026-08-03", "price": 210.0, "title": "Charizard 4/102 HGA 10 crossover PSA 10"},
    ]
    assert [s["price"] for s in pc.comparable_sales(sales, "PSA", 10.0)] == [900.0]
    # e um slab dessas certificadoras nao passa mais por carta solta LP
    lp = [
        {"date": "2026-08-01", "price": 300.0, "title": "Charizard 4/102 LP"},
        {"date": "2026-08-02", "price": 700.0, "title": "Charizard 4/102 LP CSG 8"},
        {"date": "2026-08-03", "price": 650.0, "title": "Charizard 4/102 LP AGS 8.5"},
        {"date": "2026-08-04", "price": 640.0, "title": "Charizard 4/102 LP KSA 9"},
        {"date": "2026-08-05", "price": 630.0, "title": "Charizard 4/102 LP RCG 9"},
    ]
    assert [s["price"] for s in pc.lp_sales(lp)] == [300.0]


def test_search_card_paths_unquotes_percent_encoded_slug():
    # Caso REAL 2026-09-03: "Team Rocket's Mewtwo ex 231/182" (Destined Rivals) vem
    # como /game/pokemon-destined-rivals/team-rocket%27s-mewtwo-ex-231 -- o %27
    # impedia o match do slug e a carta ficava sem pagina no PriceCharting.
    body = ('<a href="https://www.pricecharting.com/game/pokemon-destined-rivals/'
            'team-rocket%27s-mewtwo-ex-231">x</a>')
    paths = pc.search_card_paths(body)
    assert paths == ["/game/pokemon-destined-rivals/team-rocket's-mewtwo-ex-231"]
    assert pc.slug_matches(paths[0], "Team Rocket's Mewtwo ex - 231/182", "231/182")
    assert pc.choose_path(paths, "Team Rocket's Mewtwo ex - 231/182", "231/182",
                          "SV10: Destined Rivals") == paths[0]


def test_noise_sales_lots_packs_never_comparable():
    # Venda que NAO e uma carta unica (lote, bundle, playset, booster, selado,
    # colecao, "escolha", "set of", x10) entrava nas medianas e as puxava pra baixo.
    # "pack fresh" e CONDICAO, nao produto: continua valendo.
    sales = [
        {"date": "2026-08-01", "price": 900.0, "title": "Charizard 4/102 Holo BGS 9.5 GEM MINT"},
        {"date": "2026-08-02", "price": 90.0, "title": "2001 Base Set Expansion Pack #103 Charizard Holo BGS 9.5 GEM MINT"},
        {"date": "2026-08-03", "price": 50.0, "title": "Charizard lot of 3 BGS 9.5"},
        {"date": "2026-08-04", "price": 950.0, "title": "Charizard 4/102 pack fresh BGS 9.5"},
        {"date": "2026-08-05", "price": 40.0, "title": "Charizard 4/102 BGS 9.5 sealed booster bundle"},
        {"date": "2026-08-06", "price": 45.0, "title": "Charizard 4/102 BGS 9.5 - choose your card"},
        {"date": "2026-08-07", "price": 30.0, "title": "Charizard 4/102 BGS 9.5 set of 3"},
        {"date": "2026-08-08", "price": 35.0, "title": "Charizard 4/102 BGS 9.5 x10 collection"},
    ]
    assert [s["price"] for s in pc.comparable_sales(sales, "BGS", 9.5)] == [900.0, 950.0]
    lp = [
        {"date": "2026-08-01", "price": 300.0, "title": "Charizard 4/102 Holo LP"},
        {"date": "2026-08-02", "price": 120.0, "title": "Charizard Venusaur Blastoise trio LP bundle"},
        {"date": "2026-08-03", "price": 100.0, "title": "Charizard 4/102 LP x10 playset"},
        {"date": "2026-08-04", "price": 310.0, "title": "Charizard 4/102 LP pack fresh"},
    ]
    assert [s["price"] for s in pc.lp_sales(lp)] == [300.0, 310.0]


def test_console_matches_tolerates_vs_ampersand_and_split_words():
    # Casos REAIS 2026-09-03: o PC escreve "team-magma-&-team-aqua" e
    # "fire-red-&-leaf-green"; o set do catalogo e "EX Team Magma vs Team Aqua" /
    # "EX FireRed & LeafGreen". Sem tolerancia esses sets ficavam sem pagina.
    assert pc.console_matches("/game/pokemon-team-magma-&-team-aqua/blaziken-ex-89",
                              "EX Team Magma vs Team Aqua")
    assert pc.console_matches("/game/pokemon-fire-red-&-leaf-green/charizard-ex-105",
                              "EX FireRed & LeafGreen")
    assert pc.console_matches("/game/pokemon-firered-&-leafgreen/charizard-ex-105",
                              "EX FireRed & LeafGreen")
    # continua REJEITANDO outro idioma / outra edicao
    assert not pc.console_matches("/game/pokemon-japanese-base-set/charizard-4", "Base Set")
    assert not pc.console_matches("/game/pokemon-base-set-2/charizard-4", "Base Set")


def test_console_matches_series_prefix_and_series_base_sets():
    # "SM - Unbroken Bonds" usa hifen (nao ':'), e o _CODE_PREFIX so tirava "SM:".
    # E os "Base Set" de serie tem como console do PC o NOME DA SERIE.
    assert pc.clean_set_name("SM - Unbroken Bonds") == "Unbroken Bonds"
    assert pc.console_matches("/game/pokemon-unbroken-bonds/reshiram-charizard-gx-20",
                              "SM - Unbroken Bonds")
    assert pc.console_matches("/game/pokemon-evolutions/charizard-11", "XY - Evolutions")
    assert pc.console_matches("/game/pokemon-sun-&-moon/lapras-gx-35", "SM Base Set")
    assert pc.console_matches("/game/pokemon-xy/xerneas-ex-97", "XY Base Set")
    assert pc.console_matches("/game/pokemon-sword-&-shield/zacian-v-138",
                              "SWSH01: Sword & Shield Base Set")
    assert pc.console_matches("/game/pokemon-scarlet-&-violet/koraidon-ex-125",
                              "SV01: Scarlet & Violet Base Set")
    assert pc.console_matches("/game/pokemon-heartgold-&-soulsilver/ninetales-7",
                              "HeartGold SoulSilver")
    # nao afrouxa: o Base Set de 1999 nao e o Base Set do Sol & Lua
    assert not pc.console_matches("/game/pokemon-sun-&-moon/lapras-gx-35", "SM - Unbroken Bonds")
    assert not pc.console_matches("/game/pokemon-base-set/charizard-4", "SM Base Set")
    assert pc.pc_console_label("SM Base Set") == "Sun & Moon"
    assert pc.pc_console_label("Base Set") == "Base Set"


def test_norm_number_keeps_letter_prefix_of_the_number():
    # O prefixo de letras FAZ PARTE do numero no PC: charizard-gx-sv49, umbreon-h29,
    # arceus-ar1, rayquaza-sl10 (sondagem real 2026-09-03).
    assert pc.norm_number("SV49") == "sv49"
    assert pc.norm_number("TG04/TG30") == "tg4"
    assert pc.norm_number("H09") == "h9"
    assert pc.norm_number("AR1") == "ar1"
    # comportamento antigo preservado para numero so-digito
    assert pc.norm_number("006/165") == "6"
    assert pc.norm_number("4/102") == "4"
    assert pc.norm_number("95b") == "95"
    assert pc.norm_number(None) == "" and pc.norm_number("promo") == ""


def test_slug_matches_keeps_letter_prefixed_numbers():
    assert pc.slug_matches("/game/pokemon-hidden-fates/charizard-gx-sv49", "Charizard GX", "SV49")
    assert pc.slug_matches("/game/pokemon-brilliant-stars/umbreon-vmax-tg23", "Umbreon VMAX", "TG23")
    assert pc.slug_matches("/game/pokemon-astral-radiance/machamp-tg04", "Machamp", "TG04/TG30")
    assert pc.slug_matches("/game/pokemon-astral-radiance/machamp-tg4", "Machamp", "TG04")
    assert pc.slug_matches("/game/pokemon-aquapolis/umbreon-h29", "Umbreon", "H29")
    assert pc.slug_matches("/game/pokemon-arceus/arceus-ar1", "Arceus", "AR1")
    assert pc.slug_matches("/game/pokemon-call-of-legends/rayquaza-sl10", "Rayquaza", "SL10")
    # o prefixo faz parte do numero: Hidden Fates tem Charizard GX #9 E #SV49
    assert not pc.slug_matches("/game/pokemon-hidden-fates/charizard-gx-9", "Charizard GX", "SV49")
    assert not pc.slug_matches("/game/pokemon-hidden-fates/charizard-gx-sv49", "Charizard GX", "49")
    assert not pc.slug_matches("/game/pokemon-hidden-fates/charizard-gx-sv49", "Charizard GX", "SV4")


def test_console_matches_subsets_live_in_parent_set_console():
    # O PC arquiva os subconjuntos no console do set-PAI (sondagem real 2026-09-03).
    assert pc.console_matches("/game/pokemon-hidden-fates/charizard-gx-sv49", "Hidden Fates: Shiny Vault")
    assert pc.console_matches("/game/pokemon-shining-fates/charizard-vmax-sv107", "Shining Fates: Shiny Vault")
    assert pc.console_matches("/game/pokemon-brilliant-stars/umbreon-vmax-tg23",
                              "SWSH09: Brilliant Stars Trainer Gallery")
    assert pc.console_matches("/game/pokemon-astral-radiance/machamp-tg04",
                              "SWSH10: Astral Radiance Trainer Gallery")
    assert pc.console_matches("/game/pokemon-celebrations/charizard-4", "Celebrations: Classic Collection")
    assert pc.console_matches("/game/pokemon-crown-zenith/mewtwo-vstar-gg44",
                              "SWSH: Crown Zenith: Galarian Gallery")
    assert pc.console_matches("/game/pokemon-generations/flareon-ex-rc28", "Generations: Radiant Collection")
    assert pc.console_matches("/game/pokemon-legendary-treasures/mew-ex-rc24",
                              "Legendary Treasures: Radiant Collection")
    # nao mistura os dois "Shiny Vault"
    assert not pc.console_matches("/game/pokemon-shining-fates/charizard-vmax-sv107", "Hidden Fates: Shiny Vault")
    assert not pc.console_matches("/game/pokemon-hidden-fates/charizard-gx-sv49", "Shining Fates: Shiny Vault")
    assert pc.pc_console_label("Hidden Fates: Shiny Vault") == "Hidden Fates"
    assert pc.pc_console_label("SWSH09: Brilliant Stars Trainer Gallery") == "Brilliant Stars"


def test_product_path_query_uses_parent_console_and_raw_number(monkeypatch):
    seen = []

    def fake_fetch(url, cache_dir=None):
        seen.append(url)
        return '<a href="/game/pokemon-hidden-fates/charizard-gx-sv49">x</a>'

    monkeypatch.setattr(pc, "fetch_page", fake_fetch)
    assert pc.product_page_url("Charizard GX", "SV49", "Hidden Fates: Shiny Vault") ==         "https://www.pricecharting.com/game/pokemon-hidden-fates/charizard-gx-sv49"
    q = seen[0].split("q=", 1)[1].split("&", 1)[0]
    assert "SV49" in q and "Hidden" in q and "Shiny" not in q, q


def test_clean_card_name_strips_number_glued_to_hyphen_and_unclosed_parenthesis():
    assert pc.clean_card_name("Mimikyu -160/091") == "Mimikyu"       # sem espaco depois do hifen
    assert pc.clean_card_name("Ninetales -199/197") == "Ninetales"
    assert pc.clean_card_name("Ho-Oh - 010/075") == "Ho-Oh"          # hifen do NOME preservado
    assert pc.clean_card_name("Ho-Oh") == "Ho-Oh"
    assert pc.clean_card_name("Primal Kyogre EX (Alpha - 149/160)") == "Primal Kyogre EX"
    assert pc.clean_card_name("Primal Groudon EX (Omega") == "Primal Groudon EX"


def test_slug_matches_ampersand_and_lv_x_names():
    # Tag Team: o PC escreve "mewtwo-&-mew-gx-242"; Lv.X: "gengar-lv-x-97".
    assert pc.slug_matches("/game/pokemon-unified-minds/mewtwo-&-mew-gx-242", "Mewtwo & Mew GX", "242")
    assert pc.slug_matches("/game/pokemon-team-up/gengar-&-mimikyu-gx-165", "Gengar & Mimikyu GX", "165")
    assert pc.slug_matches("/game/pokemon-arceus/gengar-lv-x-97", "Gengar Lv.X", "97")
    assert pc.slug_matches("/game/pokemon-supreme-victors/charizard-g-lv-x-143", "Charizard G Lv.X", "143")
    assert not pc.slug_matches("/game/pokemon-unified-minds/mewtwo-gx-242", "Mewtwo & Mew GX", "242")
    assert not pc.slug_matches("/game/pokemon-arceus/gengar-97", "Gengar Lv.X", "97")


def test_slug_matches_pc_spellings_lvx_mega_gold_star_prime_e4_tag_team_order():
    # Sondagem real 2026-09-03: tokens que o PC poe ou tira sem mudar a carta.
    assert pc.slug_matches("/game/pokemon-diamond-&-pearl/empoleon-lvx-120", "Empoleon LV.X", "120")
    assert pc.slug_matches("/game/pokemon-rising-rivals/luxray-gl-lvx-109", "Luxray GL Lv.X", "109")
    assert pc.slug_matches("/game/pokemon-rising-rivals/infernape-lvx-108", "Infernape E4 Lv.X", "108")
    assert pc.slug_matches("/game/pokemon-xy/mega-blastoise-ex-30", "M Blastoise EX", "30")
    assert pc.slug_matches("/game/pokemon-deoxys/rayquaza-gold-star-107", "Rayquaza Star", "107")
    assert pc.slug_matches("/game/pokemon-team-rocket-returns/mudkip-gold-star-107", "Mudkip Star", "107")
    assert pc.slug_matches("/game/pokemon-heartgold-&-soulsilver/typhlosion-prime-110", "Typhlosion", "110")
    # Tag Team: o PC inverte a ordem dos dois nomes (so quando o nome tem "&")
    assert pc.slug_matches("/game/pokemon-unified-minds/psyduck-&-slowpoke-gx-217",
                           "Slowpoke & Psyduck GX", "217")
    # exatidao preservada
    assert not pc.slug_matches("/game/pokemon-base-set/shadowless-charizard-4", "Charizard", "4")
    assert not pc.slug_matches("/game/pokemon-base-set/dark-charizard-4", "Charizard", "4")
    assert not pc.slug_matches("/game/pokemon-deoxys/rayquaza-ex-102", "Rayquaza Star", "107")
    assert not pc.slug_matches("/game/pokemon-xy/mega-blastoise-ex-30", "Blastoise EX", "30")
    assert not pc.slug_matches("/game/pokemon-unified-minds/psyduck-gx-217", "Slowpoke & Psyduck GX", "217")
    assert not pc.slug_matches("/game/pokemon-team-up/gengar-&-mimikyu-gx-165", "Gengar & Mew GX", "165")


def test_product_path_falls_back_to_name_without_owner_prefix(monkeypatch):
    # EX Team Magma vs Team Aqua: o PC escreve so "kyogre-3" para "Team Aqua's Kyogre".
    html = ('<a href="/game/pokemon-team-magma-&-team-aqua/kyogre-3">a</a>'
            '<a href="/game/pokemon-team-magma-&-team-aqua/kyogre-holo-3">b</a>'
            '<a href="/game/pokemon-double-crisis/team-aqua%27s-spheal-3">c</a>')
    monkeypatch.setattr(pc, "fetch_page", lambda url, cache_dir=None: html)
    assert pc.product_page_url("Team Aqua's Kyogre", "3", "EX Team Magma vs Team Aqua") ==         "https://www.pricecharting.com/game/pokemon-team-magma-&-team-aqua/kyogre-3"
    # o fallback NAO troca de console nem de numero
    assert pc.product_page_url("Team Aqua's Kyogre", "4", "EX Team Magma vs Team Aqua") is None
    assert pc.product_page_url("Team Aqua's Kyogre", "3", "EX Deoxys") is None
    # com match exato disponivel, o fallback nem entra
    html2 = ('<a href="/game/pokemon-gym-heroes/lt-surge%27s-pikachu-81">a</a>'
             '<a href="/game/pokemon-gym-heroes/pikachu-81">b</a>')
    monkeypatch.setattr(pc, "fetch_page", lambda url, cache_dir=None: html2)
    assert pc.product_page_url("Lt. Surge's Pikachu", "81", "Gym Heroes").endswith("/lt-surge's-pikachu-81")


def test_noise_filter_does_not_eat_sets_named_collection():
    # Adaptacao COMC do backport: "Collection" e NOME DE SET em 4 sets do catalogo
    # (Legendary Collection, Generations/Legendary Treasures: Radiant Collection,
    # Celebrations: Classic Collection). Com "collection" cru na regex de ruido,
    # TODA venda desses sets era descartada e eles ficavam sem referencia nenhuma.
    ok = [
        {"date": "2026-08-01", "price": 900.0, "title": "Charizard 3/110 Legendary Collection Holo PSA 9"},
        {"date": "2026-08-02", "price": 910.0, "title": "Flareon EX RC28 Generations Radiant Collection PSA 9"},
        {"date": "2026-08-03", "price": 920.0, "title": "Mew EX RC24 Legendary Treasures Radiant Collection PSA 9"},
    ]
    bad = [
        {"date": "2026-08-04", "price": 50.0, "title": "Pokemon card collection lot of 50 PSA 9"},
        {"date": "2026-08-05", "price": 60.0, "title": "Charizard PSA 9 collection bundle"},
        {"date": "2026-08-06", "price": 70.0, "title": "Charizard PSA 9 huge collection"},
    ]
    assert [s["price"] for s in pc.comparable_sales(ok + bad, "PSA", 9.0)] == [900.0, 910.0, 920.0]
    # o token de variante "classic" (Celebrations: Classic Collection) segue mandando:
    # a venda so casa uma listagem que TAMBEM seja Classic Collection
    classic = [{"date": "2026-08-07", "price": 930.0,
                "title": "Charizard 4/102 Celebrations Classic Collection PSA 9"}]
    assert pc.comparable_sales(classic, "PSA", 9.0) == []
    assert [s["price"] for s in pc.comparable_sales(classic, "PSA", 9.0, variants={"classic"})] == [930.0]


def test_bgs10_black_followed_by_more_text_is_ambiguous_and_enters_no_basket():
    # Achado do code review (2026-09-04). "BGS 10 Black <mais texto>" e AMBIGUO:
    # o texto seguinte tanto pode ser o NOME da carta ("Black Kyurem EX") quanto o
    # resto do titulo de uma Black Label de verdade escrita sem a palavra "Label"
    # ("BGS 10 Black Base Set 4/102"). Aqui dentro nao existe o nome da carta, entao
    # nao da pra decidir -- e deixar passar joga preco de etiqueta preta (5-10x) na
    # cesta do BGS 10 comum. Ambiguo nao entra em cesta NENHUMA, mesma politica do
    # titulo que cita duas notas.
    assert pc._is_ambiguous_black_sale("BGS 10 Black Kyurem EX 154/160")
    assert pc._is_ambiguous_black_sale("Charizard BGS 10 Black Base Set 4/102 1999 Vintage")
    # NAO ambiguo: "Label" explicito, "black" encerrando a mencao, ou nome antes da nota
    assert not pc._is_ambiguous_black_sale("Black Kyurem EX BGS 10 Black Label")
    assert not pc._is_ambiguous_black_sale("Charizard 4/102 BGS 10 Black")
    assert not pc._is_ambiguous_black_sale("Charizard BGS 10 Black - Base Set")
    assert not pc._is_ambiguous_black_sale("Black Kyurem EX BGS 10")
    assert not pc._is_ambiguous_black_sale("Charizard 4/102 BGS 10")
    sales = [
        {"date": "2026-08-01", "price": 1500.0, "title": "Charizard 4/102 BGS 10"},
        {"date": "2026-08-02", "price": 1400.0, "title": "Black Kyurem EX 154 BGS 10"},
        {"date": "2026-08-03", "price": 90000.0, "title": "Charizard BGS 10 Black Base Set 4/102"},
        {"date": "2026-08-04", "price": 500.0, "title": "BGS 10 Black Kyurem EX 154/160"},
        {"date": "2026-08-05", "price": 85000.0, "title": "Charizard 4/102 BGS 10 Black Label"},
    ]
    # nem a Black Label disfarcada (90000) nem o ambiguo (500) sujam a cesta comum
    assert [s["price"] for s in pc.comparable_sales(sales, "BGS", 10.0, "")] == [1500.0, 1400.0]
    # e a cesta BLACK so aceita a etiqueta preta EXPLICITA
    assert [s["price"] for s in pc.comparable_sales(sales, "BGS", 10.0, "BLACK")] == [85000.0]


def test_owner_prefix_handles_two_word_owners():
    # Gym Heroes / Gym Challenge estao no catalogo e tem "Lt. Surge's ..." — dono de
    # DUAS palavras, que a regex do backport nao pegava (so casava um token antes do
    # "'s"). Sem isso essas cartas nao ganhavam a 2a tentativa do fallback.
    assert pc._OWNER_PREFIX.sub("", "Lt. Surge's Electabuzz") == "Electabuzz"
    assert pc._OWNER_PREFIX.sub("", "Team Aqua's Kyogre") == "Kyogre"
    assert pc._OWNER_PREFIX.sub("", "Blaine's Charizard") == "Charizard"
    assert pc._OWNER_PREFIX.sub("", "Rocket's Zapdos") == "Zapdos"
    # nao mexe em nome que nao e "de dono"
    assert pc._OWNER_PREFIX.sub("", "Charizard") == "Charizard"
    assert pc._OWNER_PREFIX.sub("", "Ho-Oh") == "Ho-Oh"
    assert pc._OWNER_PREFIX.sub("", "Farfetch'd") == "Farfetch'd"


def test_product_path_fallback_for_two_word_owner(monkeypatch):
    # o PC escreve so "electabuzz-2" para "Lt. Surge's Electabuzz" (Gym Heroes)
    html = '<a href="/game/pokemon-gym-heroes/electabuzz-2">a</a>'
    monkeypatch.setattr(pc, "fetch_page", lambda url, cache_dir=None: html)
    assert pc.product_page_url("Lt. Surge's Electabuzz", "2", "Gym Heroes") ==         "https://www.pricecharting.com/game/pokemon-gym-heroes/electabuzz-2"
    # e continua sem trocar de console nem de numero
    assert pc.product_page_url("Lt. Surge's Electabuzz", "3", "Gym Heroes") is None
    assert pc.product_page_url("Lt. Surge's Electabuzz", "2", "Gym Challenge") is None
