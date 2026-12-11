# VoxCity LAC

Modelos 3D em voxels de bairros centrais de cidades da América Latina e do Caribe, gerados com dados abertos pelo [VoxCity](https://github.com/kunifujiwara/VoxCity), e uma galeria web para explorá-los.

É a mesma ideia das "cidades de exemplo" do VoxCity (recortes de 1 km × 1 km a 5 m), mas só com cidades da região. Cada cidade traz oito análises já calculadas: forma urbana, sol em telhados e paredes, sol no chão por hora, um cenário de plantio de árvores, sombra em pontos de ônibus, céu visível, verde visível e sol no ano.

## O que há aqui

| Caminho | O que é |
|---|---|
| `cities.json` | Catálogo das cidades: nome, país, centro do recorte (longitude, latitude). |
| `build.py` | Gera o modelo de cada cidade com o VoxCity, roda as simulações e grava os dados da galeria. |
| `models/<id>.h5` | Modelo VoxCity completo de cada cidade (abre com `voxcity.generator.load_voxcity`). |
| `site/index.html` | Galeria com visualizador 3D. Um arquivo, sem bibliotecas externas. |
| `site/data/` | Dados que a galeria lê: `cities.js` (catálogo), um `<id>.js` por cidade (modelo, mapa de localização, camadas anuais) e um `<id>.sun.js` por cidade (análises de sol por hora), carregado só quando uma dessas análises é aberta. |
| `work/` | Downloads e arquivos intermediários. Pode ser apagada. |

## Cidades

| Cidade | Recorte | País |
|---|---|---|
| São Paulo | Avenida Paulista | Brasil |
| Cidade do México | Paseo de la Reforma | México |
| Bogotá | Centro Internacional | Colômbia |
| Buenos Aires | Microcentro e Obelisco | Argentina |
| Santo Domingo | Zona Colonial | República Dominicana |

Cada modelo é um recorte de 1 km × 1 km. Não representa a cidade inteira e não serve para comparar cidades.

## Ver a galeria

Abra `site/index.html` no navegador (funciona direto do disco), ou sirva a pasta:

```bash
python3 -m http.server 8802 --directory .
```

e abra `http://localhost:8802/site/`.

Na galeria: escolha a área de estudo no alto e a análise na faixa de baixo (ou use as setas esquerda e direita do teclado). Cada análise abre com uma pergunta, um texto curto e os controles próprios:

| Análise | O que mostra | Controles |
|---|---|---|
| Forma urbana | Modelo 3D com edifícios, árvores e cobertura do solo. | Girar, aproximar, mostrar árvores. |
| Superfícies dos edifícios | Sol em cada telhado e em cada parede (norte, leste, sul, oeste). | Irradiância por hora (data e hora) ou total de janeiro. |
| Sol no chão | Planta com a irradiância a 1,5 m do solo. | Data e hora; arrastar move, rolar aproxima. |
| Cenário de plantio | O mesmo mapa antes e depois de seis árvores hipotéticas de 10 m. | Antes, Com árvores, Diferença; data e hora. |
| Sombra nos pontos de ônibus | Dois mapas lado a lado: seis árvores espalhadas pelo bairro ou três perto de cada ponto. | Hora (12h a 17h), extensão do mapa, mostrar edifícios e copas. |
| Céu visível, Verde visível, Sol no ano | Camadas anuais sobre o modelo 3D. | Girar, aproximar. |

Clique (ou toque) em uma superfície ou célula para ler os valores na faixa abaixo do mapa; com o mouse, a leitura acompanha o cursor. No teclado, com o mapa em foco: setas giram ou movem, + e − aproximam e afastam, Home volta à vista inicial e Enter consulta o centro. Ao lado há um mapa de localização (OpenStreetMap) com o contorno da área de estudo. Há versões em português, espanhol e inglês. O endereço guarda cidade, análise e idioma, então pode ser compartilhado.

## Gerar de novo, ou adicionar uma cidade

O ambiente Python fica em `.venv.nosync/` (Python 3.12; o VoxCity ainda não aceita 3.14).

```bash
.venv.nosync/bin/python build.py                # todas as cidades de cities.json
.venv.nosync/bin/python build.py bogota         # uma cidade
.venv.nosync/bin/python build.py --force bogota # baixa tudo de novo
```

Para adicionar uma cidade, acrescente uma entrada em `cities.json` (id, nomes em pt/es/en, código do país, centro) e rode `build.py <id>`. O script recusa centros fora da América Latina e do Caribe.

Para recriar o ambiente do zero:

```bash
uv venv --python 3.12 .venv.nosync
uv pip install --python .venv.nosync/bin/python -r requirements.txt
```

Gere uma cidade por vez. Os servidores públicos do OpenStreetMap (Overpass) limitam pedidos simultâneos e saem do ar com frequência. O `build.py` tenta primeiro dois espelhos extras e depois a lista do próprio VoxCity. Se todos falharem, indique outro servidor:

```bash
VOXLAC_OVERPASS=https://exemplo.org/api/interpreter .venv.nosync/bin/python build.py bogota
```

## Fontes de dados

| Camada | Fonte | Observação |
|---|---|---|
| Edifícios (contorno) | OpenStreetMap, completado pelo Global Building Atlas | Edifícios que faltam no OSM entram pelo Atlas. |
| Edifícios (altura) | Valor declarado no OpenStreetMap; nos demais, Global Building Atlas | O Atlas estima alturas por satélite, com margem de erro. |
| Cobertura do solo e vias | OpenStreetMap | |
| Altura de copa | Meta e WRI, mapa global de 1 m, versão 2 | Árvores de rua pequenas podem faltar. |
| Relevo | FABDEM | Licença CC BY-NC-SA 4.0 (uso não comercial). Para outra licença, troque `dem_source` por `COPERNICUS` em `build.py`. |
| Clima para o sol | Arquivo EPW da estação mais próxima, de climate.onebuilding.org | Ano meteorológico típico. |

Nenhuma fonte exige conta.

Os arquivos em `models/` e `site/data/` contêm dados derivados dessas fontes. Quem reutilizar deve seguir a licença de cada uma: os dados do OpenStreetMap são © colaboradores do OpenStreetMap, sob a licença ODbL; o FABDEM é CC BY-NC-SA 4.0; para as demais, veja a página de cada fonte.

## Simulações

Camadas anuais, calculadas pelo VoxCity a 1,5 m do solo:

- **Céu visível**: fração dos raios lançados sobre todo o hemisfério superior que chegam ao céu (`get_sky_view_factor_map`).
- **Verde visível**: fração dos raios no campo de visão horizontal, de 30° abaixo a 30° acima do horizonte, que terminam em vegetação (`get_view_index`, modo `green`).
- **Sol no ano**: irradiação global acumulada em um ano típico, em kWh/m², com a sombra de edifícios e árvores (`get_global_solar_irradiance_using_epw`, modo `cumulative`).

Análises de sol por hora (passos 3 a 5 do `build.py`):

- **Datas e horas**: 1 de janeiro e 1 de agosto de um ano típico, das 6h às 20h, hora legal local. Cada hora é uma hora real do arquivo climático, com as nuvens daquele dia; por isso um meio-dia nublado mostra pouca diferença entre sol e sombra. O "dia de referência" de cada área é, dos dois, o que tem mais sol direto entre 12h e 17h. Ele define a data inicial, a escolha dos locais de plantio e a data da análise de pontos de ônibus.
- **Superfícies dos edifícios**: irradiância global em cada face exposta (`get_surface_view_factor` e `get_building_solar_irradiance`), resumida em um valor por célula e por lado (telhado, norte, leste, sul, oeste). O total de janeiro vem de `get_building_global_solar_irradiance_using_epw`, modo `cumulative`.
- **Sol no chão**: irradiância global horizontal a 1,5 m: direta com sombra (`get_direct_solar_irradiance_map`) mais difusa vezes a fração de céu visível. É a mesma fórmula do VoxCity; o `build.py` a aplica diretamente porque a função `get_global_solar_irradiance_using_epw` no modo `instantaneous` falha na versão 1.9.0 (erro de argumento `show_plot` repetido).
- **Cenário de plantio**: seis árvores hipotéticas de 10 m, com copa de 5 m a 10 m sobre cinco células, nos pontos de chão aberto que mais recebem sol no dia de referência, a pelo menos 150 m umas das outras e a 40 m da borda. Vias, água, edifícios e copas existentes ficam de fora. O cálculo é refeito com as árvores no modelo.
- **Pontos de ônibus**: dos pontos com nome no OpenStreetMap dentro do recorte, os dois com mais sol às 14h do dia de referência, a pelo menos 150 m um do outro. O plano A usa as seis árvores do cenário de plantio; o plano B põe três árvores a até 50 m de cada ponto. A galeria conta a área, a até 30 m dos pontos e no bairro todo, em que o sol cai pelo menos 100 W/m². Esse limite é um valor de comparação, não uma norma. Santo Domingo não tem pontos de ônibus com nome no OpenStreetMap dentro do recorte e fica sem essa análise.
- Os valores são guardados em passos de 5 W/m².

As árvores propostas servem para ilustrar o efeito da sombra. Propriedade do terreno, largura de calçada, redes subterrâneas e viabilidade do plantio exigem verificação local.

## Limites

- Resolução de 5 m. Marquises, recuos e formas de telhado não aparecem.
- As alturas estimadas por satélite têm erro. Onde a altura importa para uma decisão, confira com cadastro municipal ou levantamento local.
- Edifícios são prismas (LOD1): a mesma altura em toda a projeção.
- As simulações no chão não cobrem edifícios nem água; nesses pontos a galeria mostra cinza.
- Cada parede recebe um único valor por célula e por lado: a média da parte exposta.
- Luz refletida e obstáculos fora do recorte não entram no cálculo. Perto da borda, o modelo vê céu aberto onde pode haver edifícios.

## Crédito

Modelos e simulações feitos com o VoxCity (Kunihiko Fujiwara e colaboradores). Ao publicar resultados, cite o VoxCity como indicado no repositório dele, e as fontes de dados acima.

A estrutura da galeria (uma pergunta por análise, controle de data e hora, cenário de plantio e sombra em pontos de ônibus) segue a demonstração pública ["Sunlight across neighborhoods"](https://ycanns.github.io/voxcity-seoul/regional_demo/), feita com o VoxCity para Seul e outras cidades. O código e os dados daqui foram refeitos para as áreas da América Latina e do Caribe; nada foi copiado daquela página.
