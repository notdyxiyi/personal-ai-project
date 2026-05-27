from manim import *

config.background_color = BLACK

class RightTriangle(Scene):
    def construct(self):
        # 设置中文字体
        font = "Noto Sans CJK SC"
        
        # 标题
        title = Text("直角三角形", font=font, font_size=48, color=YELLOW)
        title.to_edge(UP)
        self.play(Write(title))
        self.wait(0.5)

        # 定义三角形的三个顶点
        # A 为直角顶点，B 为右下，C 为右上
        A = np.array([-3, -2, 0])   # 直角顶点（左下方）
        B = np.array([2, -2, 0])    # 右下顶点
        C = np.array([-3, 2, 0])    # 右上顶点

        # 绘制三角形
        triangle = Polygon(A, B, C, color=BLUE, stroke_width=4)
        triangle.set_fill(BLUE, opacity=0.2)
        self.play(Create(triangle))
        self.wait(0.5)

        # 绘制直角符号（小正方形）
        right_angle_size = 0.3
        right_angle = VGroup(
            Line(A + [right_angle_size, 0, 0], A + [right_angle_size, right_angle_size, 0], color=WHITE),
            Line(A + [0, right_angle_size, 0], A + [right_angle_size, right_angle_size, 0], color=WHITE)
        )
        self.play(Create(right_angle))
        self.wait(0.3)

        # 标注顶点标签
        label_A = Text("A", font=font, font_size=36, color=RED)
        label_A.next_to(A, DOWN + LEFT, buff=0.2)
        
        label_B = Text("B", font=font, font_size=36, color=GREEN)
        label_B.next_to(B, DOWN + RIGHT, buff=0.2)
        
        label_C = Text("C", font=font, font_size=36, color=ORANGE)
        label_C.next_to(C, UP + RIGHT, buff=0.2)

        self.play(Write(label_A), Write(label_B), Write(label_C))
        self.wait(0.5)

        # 标注边长说明
        # 直角边 AB
        ab_label = MathTex("a", color=GREEN)
        ab_label.move_to((A + B) / 2 + DOWN * 0.3)
        
        # 直角边 AC
        ac_label = MathTex("b", color=ORANGE)
        ac_label.move_to((A + C) / 2 + LEFT * 0.3)
        
        # 斜边 BC
        bc_label = MathTex("c", color=PURPLE)
        bc_label.move_to((B + C) / 2 + UP * 0.3 + RIGHT * 0.3)

        self.play(Write(ab_label), Write(ac_label), Write(bc_label))
        self.wait(1)

        # 显示勾股定理
        theorem = MathTex("a^2 + b^2 = c^2", color=YELLOW, font_size=42)
        theorem.next_to(title, DOWN, buff=0.8)
        self.play(Write(theorem))
        self.wait(2)

        # 整体闪烁高亮
        self.play(
            triangle.animate.set_stroke(width=6),
            right_angle.animate.set_color(YELLOW),
            rate_func=there_and_back,
            run_time=1
        )
        self.wait(1)
