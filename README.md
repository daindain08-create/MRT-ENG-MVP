# MRT-ENG-MVP: Fixed Synthetic Regression Reproduction Package

[![Finite checks](https://github.com/daindain08-create/MRT-ENG-MVP/actions/workflows/verify.yml/badge.svg?branch=main)](https://github.com/daindain08-create/MRT-ENG-MVP/actions/workflows/verify.yml) [![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24783551.svg)](https://doi.org/10.5281/zenodo.24783551)

[dinastand](https://orcid.org/0009-0008-5871-5451) · IHATOV RESEARCH LAB · [Research page / 論文・日本語資料](https://ihatov-research-lab.skillfulpecan32.chatgpt.site/publications/mrt/)

Smoke test for seven unscored results. 合否は未判定のまま、出力形式と件数を確認します。 [Related report / 関連論文](https://doi.org/10.5281/zenodo.24750985)

## Reproduce / 再現手順

Linux · Bash · Python 3.12. Run from the repository root.

    cd replication
    sha256sum -c SHA256SUMS.txt
    python3 -I -B src/mrt_eng_mvp.py inputs/MRT-ENG-INPUT-v{2,1,3}.json > report.json
    python3 -c 'import json; d=json.load(open("report.json")); assert d["acceptance"]=="NOT_ADJUDICATED" and len(d["results"])==7'

[Scope and original instructions](replication/) · [Archive](MRT-ENG-MVP-v0.1.2.zip) · [SHA-256](ARCHIVE.sha256)

The checks reproduce finite computations. General claims depend on the arguments in the paper. 有限範囲の検算です。一般の場合の証明は論文を参照してください。

## Citation and reuse / 引用と利用条件

dinastand (2026). *MRT-ENG-MVP: Fixed Synthetic Regression Reproduction Package*. v0.1.2, Zenodo. https://doi.org/10.5281/zenodo.24783551

See the [Zenodo record](https://doi.org/10.5281/zenodo.24783551) and original notices for terms. 原資料の利用条件を参照してください。
