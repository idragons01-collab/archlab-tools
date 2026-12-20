"""개발용: 사진 주제 이름표(assets/subjects)를 만든다. 프로그램을 쓰는 PC에서는 필요 없다.

사용: python tools/make_subjects.py <text_model_int8.onnx 와 tokenizer.json 이 있는 폴더>
모델: onnx-community/siglip2-base-patch16-224-ONNX (구글 SigLIP 2, Apache-2.0)
이름: 파일 이름에 쓸 한글. 뒤의 영어는 그 주제를 설명하는 말이며 여러 개면 / 로 나눈다.
BF 평가표 분류(bf.json, bf.bin)는 bf_subjects.txt 로 만든다. 한 분류에 여러 줄을 두고, 가장 비슷한 줄을 쓴다.
"""
import json
import sys
from pathlib import Path

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

SUBJECTS = """
철근 배근|rebar reinforcement laid on a concrete slab at a construction site/steel reinforcing bars tied in a grid
기둥 철근|vertical rebar cage of a concrete column at a construction site
벽체 철근|rebar of a concrete wall under construction
거푸집|concrete formwork panels at a construction site/wooden formwork for pouring concrete
동바리|steel shoring props supporting slab formwork
콘크리트 타설|workers pouring concrete at a construction site/concrete pump truck placing wet concrete
콘크리트 양생|fresh concrete slab curing covered with plastic sheet
콘크리트 골조|bare concrete frame structure of a building under construction
철골 구조|steel frame structure of a building under construction/steel beams and columns
터파기|excavation pit at a construction site/excavator digging foundation
흙막이|retaining wall with sheet piles and struts in a deep excavation
파일 공사|pile driving machine at a construction site/concrete foundation piles in the ground
기초|concrete building foundation under construction
잡석 다짐|crushed stone gravel base compacted on the ground
비계|scaffolding around a building under construction
안전망|green safety net covering a building under construction
타워크레인|tower crane at a construction site
굴착기|yellow excavator
덤프트럭|dump truck at a construction site
레미콘|concrete mixer truck
건설 자재|stack of construction materials at a building site
철근 자재|bundles of steel rebar stored on the ground
벽돌 쌓기|bricklaying, masonry wall under construction/concrete block wall being built
단열재|insulation boards installed on a wall/pink or white foam insulation panels
외벽 마감|finished exterior wall cladding of a building close up
외벽 석재|stone cladding panels on a building facade
외벽 벽돌|brick exterior wall of a building
금속 패널|metal panel cladding on a building facade
미장|plastering a wall with cement mortar
방수|waterproofing membrane on a flat roof or floor/green urethane waterproof coating on a rooftop
타일|ceramic tiles on a wall or floor
도장|painting a wall with paint roller
석고보드|drywall gypsum board partition under construction
경량벽 틀|metal stud framing of an interior partition wall
천장 틀|suspended ceiling metal grid frame without panels
천장|ceiling of a room
바닥|floor of an empty room
바닥 난방 배관|floor heating pipes laid in loops before concrete screed
창호|window installed in a building wall/aluminium window frame
유리 커튼월|glass curtain wall facade
출입문|door of a building/entrance door
방화문|steel fire door in a corridor
배관|pipes installed in a building/plumbing pipes
덕트|air duct on the ceiling
전기 배선|electrical wiring and conduit at a construction site
분전반|electrical distribution panel box
소화 설비|fire extinguisher or fire hydrant box on a wall
스프링클러|fire sprinkler pipes on a ceiling
실외기|air conditioner outdoor unit
보일러실|boiler room with machines and pipes
엘리베이터|elevator door in a building/elevator
계단|staircase in a building/concrete stairs
난간|handrail or guardrail railing
경사로|wheelchair ramp at a building entrance
점자블록|yellow tactile paving blocks on a sidewalk
화장실|toilet in a restroom/bathroom
장애인 화장실|accessible restroom with grab bars beside the toilet
세면대|wash basin sink
소변기|urinal in a men's restroom
주방|kitchen interior
복도|corridor hallway inside a building
로비|lobby entrance hall of a building
사무실|office interior with desks
회의실|meeting room with a table and chairs
교실|classroom with desks
강당|auditorium or gymnasium interior
침실|bedroom interior
거실|living room interior
빈 실내|empty interior room before finishing
발코니|balcony of an apartment
옥상|flat rooftop of a building
지붕|roof of a house with tiles/pitched roof
태양광 패널|solar panels
건물 전경|exterior view of a whole building/a modern building seen from the street
주택|a detached house exterior
아파트|high-rise apartment buildings
상가 건물|commercial building with shop signs
공장 창고|factory or warehouse building exterior
학교|school building exterior
체육관|gymnasium or sports hall building exterior
한옥|traditional Korean hanok house with tiled roof
전통 건축|traditional East Asian temple or palace building
건물 철거|demolition of a building with rubble
건물 균열|crack in a concrete wall
누수 흔적|water leak stain on a ceiling or wall
곰팡이|mold on a wall
녹 부식|rusted corroded steel
파손 부위|broken damaged part of a building
대지 전경|vacant lot, empty land for building
대지 경계|boundary of a land plot with a fence
경계 말뚝|survey boundary stake in the ground
측량|surveyor using a total station on a tripod
도로|paved road
보도|sidewalk pavement
주차장|parking lot with parked cars
지하 주차장|underground parking garage
담장|boundary wall or fence
옹벽|concrete retaining wall on a slope
배수로|drainage ditch or trench drain grating
맨홀|manhole cover
조경|landscaping with planted trees and shrubs
포장 공사|asphalt or block paving work
공사 안내판|construction site information sign board
간판|shop signboard
도면|architectural floor plan drawing/blueprint drawing on paper
배치도|site plan map drawing
문서|document paper with text
조감도|architectural rendering, aerial view of a building
투시도|architectural rendering of a building at eye level
건축 모형|architectural scale model
현장 회의|people with hard hats having a meeting at a construction site
작업자|construction workers wearing helmets
단체 사진|group photo of people
인물|portrait of a person
항공 사진|aerial drone photo of a city or land
산 풍경|mountain landscape
바다|sea and beach
하천|river or stream
논밭|farmland, rice field
나무 숲|trees in a forest
꽃|flower close up
하늘|sky with clouds
야경|city lights at night
음식|food on a table
자동차|car
동물|cat or dog
화면 캡처|screenshot of a computer screen
"""


def main():
    src = Path(sys.argv[1])
    tok = Tokenizer.from_file(str(src / "tokenizer.json")).compile()  # tokenizers 1.0 이상
    net = ort.InferenceSession(str(src / "text_model_int8.onnx"), providers=["CPUExecutionProvider"])

    def encode(prompts):
        ids = np.zeros((len(prompts), 64), np.int64)  # 빈자리는 0
        for row, p in zip(ids, prompts):
            e = tok.encode(p).ids[:64]
            row[:len(e)] = e
        e = net.run(["pooler_output"], {"input_ids": ids})[0]
        return e / np.linalg.norm(e, axis=1, keepdims=True)
    names, vecs = [], []
    for line in SUBJECTS.strip().splitlines():
        name, desc = line.split("|")
        prompts = [f"a photo of {d.lower()}" for d in desc.split("/")] + [f"{name} 사진"]
        e = encode(prompts)
        w = np.array([1.0] * (len(prompts) - 1) + [0.5])[:, None]   # 한글 설명은 절반만 반영
        v = (e * w).sum(0)
        names.append(name)
        vecs.append(v / np.linalg.norm(v))
    out = Path(__file__).resolve().parent.parent / "assets" / "subjects"
    out.mkdir(parents=True, exist_ok=True)
    (out / "names.json").write_text(json.dumps(names, ensure_ascii=False), encoding="utf-8")
    (out / "vectors.bin").write_bytes(np.stack(vecs).astype("<f2").tobytes())
    print(len(names), "개", np.stack(vecs).shape)

    rows = [x.split("|") for x in Path(__file__).with_name("bf_subjects.txt").read_text(encoding="utf-8").strip().splitlines()]
    e = np.concatenate([encode([f"a photo of {d}"]) for _c, d in rows])
    mid = e.mean(0) / np.linalg.norm(e.mean(0))
    less = 0.2 * (e @ mid)  # 어느 사진에나 조금씩 맞는 흔한 말은 점수를 깎는다
    (out / "bf.json").write_text(json.dumps({"code": [c for c, _d in rows], "less": [round(float(x), 5) for x in less]}), encoding="utf-8")
    (out / "bf.bin").write_bytes(e.astype("<f2").tobytes())
    print("BF", len({c for c, _d in rows}), "분류", e.shape)


if __name__ == "__main__":
    main()
