import { motion } from "motion/react";

export function BrandMark() {
  return (
    <motion.div
      whileHover={{ scale: 1.03 }}
      transition={{ duration: 0.18 }}
      className="h-12 w-12 shrink-0 overflow-hidden rounded-[13px] shadow-[0_6px_16px_-6px_rgba(45,60,48,0.28)]"
    >
      <svg
        xmlns="http://www.w3.org/2000/svg"
        viewBox="18 18 72 72"
        className="h-full w-full"
        aria-hidden="true"
      >
        <defs>
          <linearGradient
            id="mpb-hero-shell"
            x1="18"
            y1="18"
            x2="90"
            y2="90"
            gradientUnits="userSpaceOnUse"
          >
            <stop offset="0%" stopColor="#F2ECDC" />
            <stop offset="100%" stopColor="#D8CEB7" />
          </linearGradient>
          <linearGradient
            id="mpb-hero-arc"
            x1="28"
            y1="74"
            x2="80"
            y2="74"
            gradientUnits="userSpaceOnUse"
          >
            <stop offset="0%" stopColor="#E97642" />
            <stop offset="50%" stopColor="#3FAE72" />
            <stop offset="100%" stopColor="#2B8F5D" />
          </linearGradient>
          <clipPath id="mpb-hero-win">
            <rect x="21.5" y="21.5" width="65" height="65" rx="9.5" />
          </clipPath>
        </defs>

        <rect x="18" y="18" width="72" height="72" rx="14" fill="url(#mpb-hero-shell)" />
        <rect
          x="18.75"
          y="18.75"
          width="70.5"
          height="70.5"
          rx="13.25"
          fill="none"
          stroke="#B6AB92"
          strokeWidth="1.4"
        />

        <rect x="21.5" y="21.5" width="65" height="65" rx="9.5" fill="#FBF9F0" />
        <g clipPath="url(#mpb-hero-win)">
          <g stroke="#DFD7C3" strokeWidth="0.6" opacity="0.55">
            <line x1="31" y1="21.5" x2="31" y2="86.5" />
            <line x1="42.5" y1="21.5" x2="42.5" y2="86.5" />
            <line x1="54" y1="21.5" x2="54" y2="86.5" />
            <line x1="65.5" y1="21.5" x2="65.5" y2="86.5" />
            <line x1="77" y1="21.5" x2="77" y2="86.5" />
            <line x1="21.5" y1="33" x2="86.5" y2="33" />
            <line x1="21.5" y1="44.5" x2="86.5" y2="44.5" />
            <line x1="21.5" y1="56" x2="86.5" y2="56" />
            <line x1="21.5" y1="67.5" x2="86.5" y2="67.5" />
            <line x1="21.5" y1="79" x2="86.5" y2="79" />
          </g>
          <path
            d="M22.5 31 C22.5 24, 24 22.8, 31 22.8 L77 22.8 C84 22.8, 85.5 24, 85.5 31"
            fill="none"
            stroke="#DED4BE"
            strokeWidth="1.3"
            opacity="0.7"
          />
        </g>
        <rect
          x="21.5"
          y="21.5"
          width="65"
          height="65"
          rx="9.5"
          fill="none"
          stroke="#5A544A"
          strokeWidth="2"
        />

        <circle cx="27.2" cy="26.8" r="1.75" fill="#F08A5D" stroke="#423C33" strokeWidth="0.55" />
        <circle cx="32.8" cy="26.8" r="1.75" fill="#E8C36A" stroke="#423C33" strokeWidth="0.55" />
        <circle cx="38.4" cy="26.8" r="1.75" fill="#3FAE72" stroke="#1F3629" strokeWidth="0.55" />
        <rect x="61.5" y="25.7" width="12.5" height="2.2" rx="1.1" fill="#C9BFA8" />
        <rect x="75.8" y="25.7" width="5.2" height="2.2" rx="1.1" fill="#8C8372" />

        <path
          d="M30 74 C30 52, 78 52, 78 74"
          fill="none"
          stroke="#5A544A"
          strokeWidth="7.6"
          strokeLinecap="round"
        />
        <path
          d="M30 74 C30 52, 78 52, 78 74"
          fill="none"
          stroke="url(#mpb-hero-arc)"
          strokeWidth="4.5"
          strokeLinecap="round"
        />
        <circle cx="30" cy="74" r="5.5" fill="#F08A5D" stroke="#423C33" strokeWidth="1.9" />
        <circle cx="30" cy="74" r="1.85" fill="#FFFDF8" />
        <circle cx="78" cy="74" r="5.5" fill="#3FAE72" stroke="#1F3629" strokeWidth="1.9" />
        <circle cx="78" cy="74" r="1.85" fill="#FFFDF8" />

        <ellipse cx="54" cy="66.2" rx="14.5" ry="2.4" fill="#5A544A" opacity="0.15" />
        <g transform="translate(54 48) rotate(-5) scale(0.045) translate(-575 -430)">
          <g strokeLinecap="round" strokeLinejoin="round">
            <path
              d="M328,394C330,351 309,319 282,319C268,319 258,325 250,336C233,318 215,318 201,329C169,353 165,392 177,427C185,449 200,467 212,480C180,458 147,447 124,453C95,459 81,480 89,509L101,527C81,542 79,567 94,585C117,613 166,605 209,585C189,605 171,631 171,659C170,690 184,716 204,722C220,727 237,718 249,708C262,730 285,733 302,719C320,705 327,680 327,651Z"
              fill="#80C440"
              stroke="#18201A"
              strokeWidth="22"
            />
            <path
              d="M258,555C243,493 264,442 315,400C409,323 585,273 735,270C839,265 922,287 981,341C1041,395 1074,479 1062,555L1059,570C800,590 500,580 258,555Z"
              fill="#F68E2C"
            />
            <path
              d="M258,555C500,580 800,590 1059,570C1048,637 1007,690 943,729C889,763 817,770 739,769C614,770 486,742 391,701C311,666 268,616 258,555Z"
              fill="#F3DDC4"
            />
            <path
              d="M258,555C243,493 264,442 315,400C409,323 585,273 735,270C839,265 922,287 981,341C1041,395 1074,479 1062,555C1053,628 1007,690 943,729C889,763 817,770 739,769C614,770 486,742 391,701C311,666 268,616 258,555Z"
              fill="none"
              stroke="#18201A"
              strokeWidth="22"
            />
            <path
              d="M692,484a44,45 0 1,0 88,0a44,45 0 1,0 -88,0z"
              fill="#FFFFFF"
              stroke="#141413"
              strokeWidth="20"
            />
            <path
              d="M905,485a43,44 0 1,0 86,0a43,44 0 1,0 -86,0z"
              fill="#FFFFFF"
              stroke="#141413"
              strokeWidth="20"
            />
            <path d="M712,485a25,26 0 1,0 50,0a25,26 0 1,0 -50,0z" fill="#080909" />
            <path d="M923,485a25,26 0 1,0 50,0a25,26 0 1,0 -50,0z" fill="#080909" />
            <path
              d="M801,588H894C880,611 864,633 849,643C834,639 815,613 801,588Z"
              fill="#080909"
            />
            <path
              d="M770,274C766,235 768,191 773,158L794,147C798,188 797,235 809,274Z"
              fill="#83C83E"
              stroke="#18241B"
              strokeWidth="20"
            />
            <path
              d="M792,143C788,119 759,93 727,86C694,78 663,85 641,99C615,115 613,135 628,153C650,179 696,185 730,180C756,178 782,167 792,153Z"
              fill="#83C83E"
              stroke="#18241B"
              strokeWidth="20"
            />
            <path
              d="M794,143C799,117 831,101 864,101C900,98 930,111 950,130C970,148 971,168 950,183C929,198 894,200 864,195C829,190 797,174 794,151Z"
              fill="#83C83E"
              stroke="#18241B"
              strokeWidth="20"
            />
          </g>
        </g>
      </svg>
    </motion.div>
  );
}
