// B급stamp 편집 줄 아이콘 (B급PDF 1.9.6과 같은 꽉 찬 그림, 24x24 그리드).
// 기본은 채우기, class="s"는 굵은 선. fill-rule="evenodd" 로 안쪽을 비운다.
const E = 'fill-rule="evenodd"';
module.exports = {
 k_mak: '<ellipse class="s w24" cx="12" cy="12" rx="6.8" ry="9.6"/><rect x="9" y="6.2" width="6" height="2.6" rx=".8"/><rect x="9" y="10.7" width="6" height="2.6" rx=".8"/><rect x="9" y="15.2" width="6" height="2.6" rx=".8"/>',
 k_round: '<circle class="s w24" cx="12" cy="12" r="9.6"/><rect x="7.2" y="7.2" width="4.2" height="4.2" rx=".8"/><rect x="12.6" y="7.2" width="4.2" height="4.2" rx=".8"/><rect x="7.2" y="12.6" width="4.2" height="4.2" rx=".8"/><rect x="12.6" y="12.6" width="4.2" height="4.2" rx=".8"/>',
 k_office: '<circle class="s w24" cx="12" cy="12" r="9.8"/><circle class="s w2" cx="12" cy="12" r="5.4"/><circle cx="12" cy="4.4" r="1.4"/><rect x="9.6" y="10.9" width="4.8" height="2.2" rx=".7"/>',
 k_copy: '<rect class="s w24" x="1.8" y="7" width="20.4" height="10" rx="1.3"/><rect x="15.4" y="7" width="6.8" height="10" rx="1"/><rect x="4.3" y="10.8" width="8.8" height="2.4" rx=".8"/>',
 k_plate: '<rect class="s w24" x="2" y="4" width="20" height="16" rx="1.5"/><rect x="5.2" y="7.4" width="13.6" height="2.4" rx=".8"/><rect x="5.2" y="11" width="10" height="2" rx=".7"/><rect x="5.2" y="14.4" width="12" height="2" rx=".7"/>',
 k_reuse: `<path ${E} d="M1.5 9.6 17.6 3.2 22.5 14.4 6.4 20.8zM7.2 12.9l8.4-3.3.8 1.9-8.4 3.3z"/>`,
 font: `<path ${E} d="M9.8 2.8h4.4L21.4 21h-4.3l-1.5-4.3H8.4L6.9 21H2.6zM12 7.9 9.7 13.4h4.6z"/>`,
 size: '<path class="s w26" d="M6 18 18 6"/><path d="M12.6 2.6H21.4v8.8z"/><path d="M11.4 21.4H2.6v-8.8z"/>',
 angle: '<path class="s w26" d="M3 20h18M3 20 15 5"/><path class="s w24" d="M10.5 20a7.5 7.5 0 0 0-2.8-5.85"/>',
 shape: '<ellipse cx="7.8" cy="12" rx="5.6" ry="8.8"/><rect x="13.6" y="6" width="8.6" height="12" rx="1.6"/>',
 layout: '<rect x="2.5" y="2.5" width="8.5" height="8.5" rx="1.5"/><rect x="13" y="2.5" width="8.5" height="8.5" rx="1.5"/><rect x="2.5" y="13" width="8.5" height="8.5" rx="1.5"/><rect x="13" y="13" width="8.5" height="8.5" rx="1.5"/>',
 mark: '<path d="M12 1.8l3 6.3 6.9.9-5 4.8 1.2 6.8L12 17.3l-6.1 3.3 1.2-6.8-5-4.8 6.9-.9z"/>',
 order: '<path class="s w26" d="M17 3v13M7 3v13"/><path d="M12.8 15.2h8.4L17 21.5zM2.8 15.2h8.4L7 21.5z"/>',
 add_in: '<rect class="s w24" x="2.5" y="2.5" width="19" height="19" rx="2"/><circle class="s w24" cx="9.2" cy="10" r="3"/><rect x="15" y="6" width="2.6" height="12.5" rx=".8"/><rect x="6.2" y="16" width="7" height="2.4" rx=".8"/>',
 border: '<rect x="3" y="4" width="18" height="1.6" rx=".8"/><rect x="3" y="9.4" width="18" height="3" rx="1.2"/><rect x="3" y="15.6" width="18" height="4.6" rx="1.6"/>',
 color: '<path d="M12 2s7 7.4 7 12.3a7 7 0 0 1-14 0C5 9.4 12 2 12 2z"/>',
 worn: `<path ${E} d="M12 2s7 7.4 7 12.3a7 7 0 0 1-14 0C5 9.4 12 2 12 2zM9 13.2a1.3 1.3 0 1 0 .01 0zM12.8 16.6a1.1 1.1 0 1 0 .01 0zM14.4 11.6a.9.9 0 1 0 .01 0z"/>`,
 png: `<path ${E} d="M4 3.5h16a2 2 0 0 1 2 2v13a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2v-13a2 2 0 0 1 2-2zM4.4 5.9v10.6l4.4-4.6 3.4 3.5 2.3-2.3 5.1 5.2V5.9zM16 7.4a1.9 1.9 0 1 0 .01 0z"/>`,
 pdf: `<path ${E} d="M6 2h8.2L19 6.8V21a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1zM8 11.6v1.8h8v-1.8zm0 3.4v1.8h8V15zm0 3.4V20h5v-1.6z"/>`,
 to_bpdf: '<path d="M9 2.5h6v4.6a3 3 0 0 1-1.2 2.4V12h5a2.2 2.2 0 0 1 2.2 2.2V17H3v-2.8A2.2 2.2 0 0 1 5.2 12h5V9.5A3 3 0 0 1 9 7.1z"/><rect x="3" y="19" width="18" height="2.6" rx="1.2"/>',
 reseed: '<path class="s w26" d="M19.5 12a7.5 7.5 0 0 1-12.6 5.5"/><path class="s w26" d="M4.5 12a7.5 7.5 0 0 1 12.6-5.5"/><path d="M20.6 2.6v6.8h-6.8z"/><path d="M3.4 21.4v-6.8h6.8z"/>',
 lines: '<rect x="3" y="4.5" width="18" height="2.4" rx="1"/><rect x="3" y="9.2" width="13" height="2.4" rx="1"/><rect x="3" y="13.9" width="18" height="2.4" rx="1"/><rect x="3" y="18.6" width="10" height="2.4" rx="1"/>',
 real_size: '<rect class="s w2" x="2" y="7.5" width="20" height="9" rx="1"/><path class="s w2" d="M6 7.5v3.5M10 7.5v5M14 7.5v3.5M18 7.5v5"/>',
 blank: '',
};
