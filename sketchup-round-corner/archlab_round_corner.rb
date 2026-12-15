# encoding: UTF-8
# 건축실험실 라운드 코너 - 확장 등록 파일
require 'sketchup.rb'
require 'extensions.rb'

module ArchLab
  module RoundCorner
    unless file_loaded?(__FILE__)
      ex = SketchupExtension.new('라운드 코너 (건축실험실)', File.join('archlab_round_corner', 'main'))
      ex.description = '각진 모델의 모서리를 둥글게(라운드) 또는 모따기(베벨) 합니다. 엣지·면·그룹 선택 지원.'
      ex.version = '1.1.0'
      ex.creator = '건축실험실'
      ex.copyright = '2026 건축실험실'
      Sketchup.register_extension(ex, true)
      file_loaded(__FILE__)
    end
  end
end
