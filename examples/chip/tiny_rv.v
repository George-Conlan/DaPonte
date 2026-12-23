// tiny_rv: a small single-cycle RV32I core (no CSRs, no interrupts, no byte or halfword loads), written for
// Da Ponte's chip-flow reference project (roadmap item 124). Instructions come in on a port from an external
// memory; data memory is 16 words inside the core.
module tiny_rv (
    input  wire        clk,
    input  wire        rst,
    output wire [31:0] pc_out,
    input  wire [31:0] instr,
    output wire [31:0] x10_out
);
    reg  [31:0] pc;
    reg  [31:0] regs [0:31];
    reg  [31:0] dmem [0:15];

    wire [6:0]  opcode = instr[6:0];
    wire [4:0]  rd     = instr[11:7];
    wire [2:0]  funct3 = instr[14:12];
    wire [4:0]  rs1    = instr[19:15];
    wire [4:0]  rs2    = instr[24:20];
    /* verilator lint_off UNUSEDSIGNAL */
    wire [6:0]  funct7 = instr[31:25];  // only bit 5 (SUB, SRA) matters in RV32I
    /* verilator lint_on UNUSEDSIGNAL */

    wire [31:0] imm_i = {{20{instr[31]}}, instr[31:20]};
    wire [31:0] imm_s = {{20{instr[31]}}, instr[31:25], instr[11:7]};
    wire [31:0] imm_b = {{19{instr[31]}}, instr[31], instr[7], instr[30:25], instr[11:8], 1'b0};
    wire [31:0] imm_u = {instr[31:12], 12'b0};
    wire [31:0] imm_j = {{11{instr[31]}}, instr[31], instr[19:12], instr[20], instr[30:21], 1'b0};

    wire [31:0] a = (rs1 == 5'd0) ? 32'd0 : regs[rs1];
    wire [31:0] b = (rs2 == 5'd0) ? 32'd0 : regs[rs2];

    wire is_op    = opcode == 7'b0110011;
    wire is_opimm = opcode == 7'b0010011;
    wire is_load  = opcode == 7'b0000011;
    wire is_store = opcode == 7'b0100011;
    wire is_branch = opcode == 7'b1100011;
    wire is_jal   = opcode == 7'b1101111;
    wire is_jalr  = opcode == 7'b1100111;
    wire is_lui   = opcode == 7'b0110111;
    wire is_auipc = opcode == 7'b0010111;

    wire [31:0] op2 = is_op ? b : imm_i;
    wire        sub = is_op && funct7[5];
    reg  [31:0] alu;
    always @(*) begin
        case (funct3)
            3'b000: alu = sub ? a - op2 : a + op2;
            3'b001: alu = a << op2[4:0];
            3'b010: alu = {31'b0, $signed(a) < $signed(op2)};
            3'b011: alu = {31'b0, a < op2};
            3'b100: alu = a ^ op2;
            3'b101: alu = funct7[5] ? $signed(a) >>> op2[4:0] : a >> op2[4:0];
            3'b110: alu = a | op2;
            default: alu = a & op2;
        endcase
    end

    reg take;
    always @(*) begin
        case (funct3)
            3'b000: take = a == b;
            3'b001: take = a != b;
            3'b100: take = $signed(a) < $signed(b);
            3'b101: take = $signed(a) >= $signed(b);
            3'b110: take = a < b;
            3'b111: take = a >= b;
            default: take = 1'b0;
        endcase
    end

    /* verilator lint_off UNUSEDSIGNAL */
    wire [31:0] addr = a + (is_store ? imm_s : imm_i);  // word addresses into 16 words: bits 5:2
    /* verilator lint_on UNUSEDSIGNAL */
    wire [31:0] load = dmem[addr[5:2]];
    wire [31:0] pc4 = pc + 32'd4;

    reg  [31:0] wdata;
    reg         wen;
    always @(*) begin
        wen = 1'b1;
        if (is_op || is_opimm) wdata = alu;
        else if (is_load)      wdata = load;
        else if (is_jal || is_jalr) wdata = pc4;
        else if (is_lui)       wdata = imm_u;
        else if (is_auipc)     wdata = pc + imm_u;
        else begin wdata = 32'd0; wen = 1'b0; end
    end

    wire [31:0] next_pc = is_jal ? pc + imm_j
                        : is_jalr ? ((a + imm_i) & ~32'd1)
                        : (is_branch && take) ? pc + imm_b
                        : pc4;

    integer i;
    always @(posedge clk) begin
        if (rst) begin
            pc <= 32'd0;
            for (i = 0; i < 32; i = i + 1) regs[i] <= 32'd0;
        end else begin
            pc <= next_pc;
            if (wen && rd != 5'd0) regs[rd] <= wdata;
            if (is_store) dmem[addr[5:2]] <= b;
        end
    end

    assign pc_out = pc;
    assign x10_out = regs[10];
endmodule
