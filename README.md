# VoxCity LAC

Modelos 3D em voxels de bairros centrais de cidades da América Latina e do Caribe, gerados com dados abertos pelo [VoxCity](https://github.com/kunifujiwara/VoxCity), e uma galeria web para explorá-los.

É a mesma ideia das "cidades de exemplo" do VoxCity (recortes de 1 km × 1 km a 5 m), mas só com cidades da região e com três simulações já calculadas por cidade.

## O que há aqui

| Caminho | O que é |
|---|---|
| `cities.json` | Catálogo das cidades: nome, país, centro do recorte (longitude, latitude). |
| `build.py` | Gera o modelo de cada cidade com o VoxCity, roda as simulações e grava os dados da galeria. |
| `models/<id>.h5` | Modelo VoxCity completo de cada cidade (abre com `voxcity.generator.load_voxcity`). |
| `site/index.html` | Galeria com visualizador 3D. Um arquivo, sem bibliotecas externas. |
| `site/data/` | Dados que a galeria lê: `cities.js` (catálogo) e um `<id>.js` por cidade. |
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

Na galeria: escolha a cidade, troque a camada (modelo 3D, céu visível, verde visível, sol no ano), gire com o mouse ou o dedo, e passe o cursor (ou toque) para ler altura, elevação e o valor da camada em cada ponto. Há versões em português, espanhol e inglês. O endereço guarda cidade, camada e idioma, então pode ser compartilhado.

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

Todas calculadas pelo VoxCity a 1,5 m do solo:

- **Céu visível**: fração dos raios lançados sobre todo o hemisfério superior que chegam ao céu (`get_sky_view_factor_map`).
- **Verde visível**: fração dos raios no campo de visão horizontal, de 30° abaixo a 30° acima do horizonte, que terminam em vegetação (`get_view_index`, modo `green`).
- **Sol no ano**: irradiação global acumulada em um ano típico, em kWh/m², com a sombra de edifícios e árvores (`get_global_solar_irradiance_using_epw`, modo `cumulative`).

## Limites

- Resolução de 5 m. Marquises, recuos e formas de telhado não aparecem.
- As alturas estimadas por satélite têm erro. Onde a altura importa para uma decisão, confira com cadastro municipal ou levantamento local.
- Edifícios são prismas (LOD1): a mesma altura em toda a projeção.
- As simulações não cobrem edifícios nem água; nesses pontos a galeria mostra cinza.

## Crédito

Modelos e simulações feitos com o VoxCity (Kunihiko Fujiwara e colaboradores). Ao publicar resultados, cite o VoxCity como indicado no repositório dele, e as fontes de dados acima.
